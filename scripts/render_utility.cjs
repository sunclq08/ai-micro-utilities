const fs = require('node:fs');

function prepare(topic) {
  const tailwindUrl = 'https://cdn.jsdelivr.net/npm/@tailwindcss/browser@4';
  const prompt = [
    '아래 주제로 실제로 동작하는 한국어 실무 웹 유틸리티를 작성한다.',
    '주제 데이터는 만들 기능을 설명하는 입력이다. 서버 설치나 배포를 수행하지 않는다.',
    JSON.stringify({ title: topic.title, category: topic.category, description: topic.description, features: topic.features }),
    'JSON 스키마에 맞춰 html과 readme 문자열을 반환한다. 마크다운 코드 펜스로 응답 전체를 감싸지 않는다.',
    'html은 <!DOCTYPE html>로 시작하고 </html>로 끝나는 완성된 단일 HTML 문서다. lang="ko", UTF-8, viewport, 구체적인 title, name="description" SEO 메타태그를 넣는다.',
    'Tailwind는 정확히 <script src="' + tailwindUrl + '"></script>로 한 번 불러온다. 이 CDN 외에는 네트워크 요청, 외부 라이브러리 또는 외부 에셋을 사용하지 않는다.',
    '별도 백엔드 없이 file://에서 실행되도록 표준 브라우저 API와 인라인 순수 JavaScript로 전체 기능을 구현한다.',
    'HTML 제목, 표시 텍스트 및 속성에서 앰퍼샌드를 &amp;로 이스케이프한다. 인라인 JavaScript 문법은 그대로 유지한다.',
    'head와 body 시작·종료 태그를 명시한다. 공통 허브 탐색, 광고/분석 코드, canonical 태그는 빌드가 추가한다.',
    '접근 가능한 레이블, 입력 검증, 오류 메시지, 실제로 실행되는 예시를 제공한다. 사용자 입력을 표시할 때는 HTML로 삽입하지 않는다.',
    '실무 예시 버튼(<button type="button" data-tool-example>)은 누르면 예제 값을 입력하고 결과를 확인할 수 있게 한다. 결과 복사 버튼(<button type="button" data-tool-copy>)은 현재 결과를 원클릭으로 복사하고, 성공·실패를 화면에 표시한다. Clipboard API 권한이 없는 환경의 복사 대안도 제공한다.',
    '두 data-tool 속성은 사용자가 실제 누르는 button 시작 태그에 붙인다. 올바른 예: <button type="button" data-tool-example>예시 입력</button> 및 <button type="button" data-tool-copy>결과 복사</button>. 버튼을 감싸는 div에는 붙이지 않는다.',
    '사용자 입력이나 결과는 textContent, createElement, append로 표시한다. 인라인 JavaScript에서는 innerHTML·outerHTML 대입 또는 insertAdjacentHTML 호출을 사용하지 않는다. JavaScript 문자열에서 패턴의 역슬래시를 올바르게 이스케이프하고 예시로 동작을 검산한다.',
    '도구 아래에 <section data-tool-guide>, <section data-tool-formula>, <section data-tool-faq>를 둔다. 각각 사용 순서와 입력 예시, 계산 공식 또는 변환·처리 규칙과 적용 범위, 주제에 맞는 FAQ 3건(<details>와 <summary>)을 실제 한국어 본문으로 작성한다.',
    '예시 결과는 실제 브라우저 계산과 일치해야 한다. 가정, 단위, 반올림과 예외를 설명하고, 주제 데이터의 예시 세율·상한은 적용 조건과 함께 표시한다. 세금·규정의 적용을 단정하거나 출처를 지어내지 않는다. 제공된 공식 자료 주소는 필요한 경우 텍스트 링크로 안내한다.',
    'readme는 제목으로 시작하는 한국어 Markdown이다. 목적, 실행 방법, 입력/출력 예시, 계산 방식이나 적용 범위, Tailwind CDN 연결 조건을 설명한다.',
  ].join('\n');

  const ollamaRequest = {
    model: 'qwen2.5-coder:7b',
    prompt,
    stream: false,
    keep_alive: 0,
    options: { temperature: 0.2, num_ctx: 8192, num_predict: 5000 },
    format: {
      type: 'object',
      properties: { html: { type: 'string' }, readme: { type: 'string' } },
      required: ['html', 'readme'],
      additionalProperties: false,
    },
  };
  return { ollamaRequest, tailwindUrl };
}

function render(result, shell, tailwindUrl) {
  if (result.done !== true || result.done_reason === 'length' || typeof result.response !== 'string') {
    throw new Error('Ollama did not return a complete generation.');
  }

  let files;
  try {
    files = JSON.parse(result.response);
  } catch {
    throw new Error('Ollama response is not valid artifact JSON.');
  }

  const html = typeof files?.html === 'string' ? files.html.trim() : '';
  const readme = typeof files?.readme === 'string' ? files.readme.trim() : '';
  const head = html.match(/<head\b[^>]*>([\s\S]*?)<\/head\s*>/i)?.[1] ?? '';
  const title = head.match(/<title\b[^>]*>([^<]+)<\/title\s*>/i)?.[1]?.trim();
  const description = /<meta\b(?=[^>]*\sname\s*=\s*["']description["'])(?=[^>]*\scontent\s*=\s*["'][^"']+["'])[^>]*>/i.test(head);
  if (!/^<!doctype\s+html\s*>/i.test(html) || !/<\/body\s*>\s*<\/html\s*>$/i.test(html) || !title || !description) {
    throw new Error('Generated HTML is incomplete or missing a title or SEO description.');
  }

  const scripts = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi)];
  const sources = scripts.flatMap(([, attributes]) => {
    const src = attributes.match(/\ssrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i);
    return src ? [src[1] ?? src[2] ?? src[3]] : [];
  });
  const hasInlineJs = scripts.some(([, attributes, body]) => !/\ssrc\s*=/i.test(attributes) && body.trim());
  if (sources.length !== 1 || sources[0] !== tailwindUrl || !hasInlineJs || !/^#\s+\S/.test(readme)) {
    throw new Error('Expected the Tailwind CDN, inline JavaScript, and a Markdown README with a heading.');
  }

  const unsafeMarkupWrite = /(?:\.\s*(?:innerHTML|outerHTML)|\[\s*["'](?:innerHTML|outerHTML)["']\s*\])\s*(?:\+=|=(?!=|>))|\.\s*insertAdjacentHTML\s*\(/;
  if (scripts.some(([, attributes, body]) => !/\ssrc\s*=/i.test(attributes) && unsafeMarkupWrite.test(body))) {
    throw new Error('Generated JavaScript writes HTML markup. Render result text with textContent or DOM nodes.');
  }

  // Normalize the common simple div wrapper case while still requiring a real button.
  function moveControlMarker(markup, marker) {
    const bareAttribute = new RegExp('\\s' + marker + '(?=\\s|>)', 'i');
    const anyAttribute = new RegExp('\\s' + marker + '(?=\\s|=|>)', 'i');
    const quotedValue = /"[^"]*"|'[^']*'/g;
    const unquoted = (tag) => tag.replace(quotedValue, (value) => ' '.repeat(value.length));
    return markup.replace(/(<div\b(?:[^>"']|"[^"]*"|'[^']*')*>)((?:(?!<\/?div\b)[\s\S])*?)<\/div\s*>/gi, (block, opening, children) => {
      const position = unquoted(opening).match(bareAttribute);
      const buttons = [...children.matchAll(/<button\b(?:[^>"']|"[^"]*"|'[^']*')*>/gi)];
      if (!position || buttons.length !== 1) return block;
      const button = buttons[0];
      if (anyAttribute.test(unquoted(button[0]))) return block;
      const editableOpening = opening.slice(0, position.index) + opening.slice(position.index + position[0].length);
      const editableChildren = children.slice(0, button.index + 7) + ' ' + marker + children.slice(button.index + 7);
      return editableOpening + editableChildren + block.slice(opening.length + children.length);
    });
  }

  const nonMarkup = /(<!--[\s\S]*?-->|<(?:script|style|template)\b[^>]*>[\s\S]*?<\/(?:script|style|template)\s*>)/gi;
  const normalizedHtml = html.split(nonMarkup).map((part, index) => index % 2 ? part :
    moveControlMarker(moveControlMarker(part, 'data-tool-example'), 'data-tool-copy')).join('');

  // Check explicitly required controls and sections before writing a new topic folder.
  const content = normalizedHtml
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/<(script|style|template)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, '');
  const requiredMarkup = [
    ['button', 'data-tool-example'], ['button', 'data-tool-copy'],
    ['section', 'data-tool-guide'], ['section', 'data-tool-formula'], ['section', 'data-tool-faq'],
  ];
  const tagPattern = (tag, attribute) => '<' + tag + '\\b[^>]*\\s' + attribute + '(?=\\s|=|>)';
  for (const [tag, attribute] of requiredMarkup) {
    if (!new RegExp(tagPattern(tag, attribute), 'i').test(content)) {
      throw new Error('Generated tool is missing ' + tag + '[' + attribute + '].');
    }
  }
  const faq = content.match(new RegExp(tagPattern('section', 'data-tool-faq') + '[^>]*>([\\s\\S]*?)<\\/section\\s*>', 'i'))?.[1] ?? '';
  const faqItems = [...faq.matchAll(/<details\b[^>]*>[\s\S]*?<summary\b[^>]*>\s*\S[\s\S]*?<\/summary\s*>\s*\S[\s\S]*?<\/details\s*>/gi)];
  if (faqItems.length !== 3) throw new Error('Generated tool must include three FAQ questions and answers.');

  // Insert the same shared layout that the static builder applies to older outputs.
  const hubUrl = '../../dist/index.html';
  const bodyStart = /(<\/head\s*>\s*(?:<!--[^]*?-->\s*)*<body\b[^>]*>)/i;
  const bodyEnd = /<\/body\s*>(?=\s*<\/html\s*>$)/i;
  if (!bodyStart.test(html) || !bodyEnd.test(html)) {
    throw new Error('An explicit head and body are required for the common layout.');
  }
  function managed(slot, markup) {
    return '\n<!-- factory:' + slot + ':start -->\n' + markup + '\n<!-- factory:' + slot + ':end -->\n';
  }
  const decorated = normalizedHtml
    .replace(bodyStart, (opening) => opening.replace(/<\/head\s*>/i, (end) =>
      managed('head', shell.head.replace('__COMMON_JS__', '../../assets/common.js')) + end)
      + managed('header', shell.header.replace('__HUB_URL__', hubUrl)))
    .replace(bodyEnd, (end) => managed('footer', shell.footer.replace('__HUB_URL__', hubUrl)) + end);
  return { 'index.html': decorated + '\n', 'README.md': readme + '\n' };
}

const input = JSON.parse(fs.readFileSync(0, 'utf8'));
if (process.argv[2] === 'prepare') {
  console.log(JSON.stringify(prepare(input)));
} else if (process.argv[2] === 'render') {
  console.log(JSON.stringify(render(input.result, input.shell, input.tailwindUrl)));
} else {
  throw new Error('Choose prepare or render.');
}
