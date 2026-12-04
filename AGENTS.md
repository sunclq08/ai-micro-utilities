C:\ai-income-factory\
├── AGENTS.md              # Codex용 마스터 지침서 (하드웨어·아키텍처 규칙)
├── npu_worker\            # Windows 네이티브 실행 (OpenVINO + FastAPI)
├── docker\                # WSL2/Docker 실행 (n8n, Ollama)
├── workflows\             # n8n 임포트용 자동화 워크플로우 JSON
├── scripts\               # 헬스체크, 패키징, GitHub PR 자동화 스크립트
└── outputs\               # 생성된 웹 유틸리티 / 템플릿 / 문서 결과물

# Project: Local AI Micro-Income Automation Factory

## Hardware & Environment Constraints (STRICT)
- Host OS: Windows 11 (Intel Core Ultra 9 285K, 64GB RAM)
- NPU: Intel AI Boost (Must run natively on Windows via OpenVINO; NEVER inside Docker/WSL2)
- GPU: NVIDIA RTX 4060 8GB VRAM (Runs via Docker/Ollama)
- Memory/Power Rule:
  1. Never load multiple heavy models on RTX 4060 simultaneously.
  2. Always set `OLLAMA_KEEP_ALIVE=0` so VRAM is freed immediately after inference.
  3. Use NPU (port 8001) for lightweight filtering/classification/embedding.
  4. Use RTX 4060 (Ollama, `qwen2.5-coder:7b`) ONLY for code/content generation in scheduled batches.

## Architecture
- `npu_worker/`: Windows native FastAPI server on `0.0.0.0:8001` using OpenVINO (`device="NPU"`).
- `docker/`: `docker-compose.yml` running `n8n` (port 5678) and `ollama` (port 11434) with `host.docker.internal` enabled.
- Safety Rule: NEVER auto-publish directly to production/live stores. Always output to `outputs/` or create a GitHub Pull Request for final human approval.