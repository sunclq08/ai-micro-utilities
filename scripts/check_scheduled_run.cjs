'use strict';

const { DatabaseSync } = require('node:sqlite');
const { parse } = require('/usr/local/lib/node_modules/n8n/node_modules/flatted');

const workflowId = 'RB89DDDFUSssS6vu';
const scheduleNode = 'Daily at 02:00';
const prNode = 'Validate and Open GitHub PR';
const prUrl = /^https:\/\/github\.com\/sunclq08\/ai-micro-utilities\/pull\/[1-9]\d*$/i;

function parseRecords(stdout) {
  return (stdout || '').split(/\r?\n/).flatMap((line) => {
    if (!line.startsWith('{')) return [];
    try {
      return [JSON.parse(line)];
    } catch {
      return [];
    }
  });
}

function summarize(row, result = {}) {
  if (!row) return { outcome: 'missed' };
  const summary = { execution: row.id, state: row.status, lastNode: result.lastNodeExecuted || null };
  if (['new', 'running', 'waiting'].includes(row.status)) return { outcome: 'unfinished', ...summary };
  if (row.status !== 'success') return { outcome: 'execution_failed', ...summary };

  const runs = result.runData || {};
  if (!runs[scheduleNode]) return { outcome: 'unverifiable', ...summary };
  const stdout = runs[prNode]?.at(-1)?.data?.main?.[0]?.[0]?.json?.stdout;
  const opened = parseRecords(stdout).find((item) => ['pr_created', 'already_has_pr'].includes(item?.status) && prUrl.test(item.url));
  if (!opened) return { outcome: 'no_new_pr', ...summary };
  return { outcome: opened.status, ...summary, topic: opened.topic, url: opened.url };
}

function main() {
  const start = new Date(process.argv[2]);
  if (Number.isNaN(start.getTime())) throw new Error('Expected the UTC time of the 02:00 schedule.');
  const deadline = new Date(start.getTime() + 20 * 60_000);
  const db = new DatabaseSync('/home/node/.n8n/database.sqlite', { readOnly: true });
  try {
    const rows = db.prepare(`
      SELECT e.id, e.status, d.data
      FROM execution_entity AS e
      LEFT JOIN execution_data AS d ON d.executionId=e.id
      WHERE e.workflowId=? AND e.mode='trigger'
        AND julianday(coalesce(e.startedAt,e.createdAt)) >= julianday(?)
        AND julianday(coalesce(e.startedAt,e.createdAt)) < julianday(?)
      ORDER BY e.id DESC
    `).all(workflowId, start.toISOString(), deadline.toISOString());
    const results = rows.map((row) => summarize(row, row.data ? parse(row.data).resultData : undefined));
    console.log(JSON.stringify(results.find((result) => ['pr_created', 'already_has_pr'].includes(result.outcome)) ?? results[0] ?? summarize()));
  } finally {
    db.close();
  }
}

if (require.main === module) main();
module.exports = { summarize };
