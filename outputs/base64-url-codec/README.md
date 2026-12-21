# Base64·URL 인코더/디코더

한글을 포함한 UTF-8 텍스트와 Base64 또는 URL 구성 요소 표기를 양방향 변환하는 실무 웹 유틸리티입니다.

## 실행 방법
1. HTML 파일을 로컬에서 열기 (예: `file://path/to/index.html`).
2. 입력 텍스트를 입력하고 "제출" 버튼 클릭 또는 Enter 키 입력.
3. 결과는 화면에 표시됩니다.
4. "예시 입력" 버튼을 클릭하여 예시 값을 사용할 수 있습니다.
5. "결과 복사" 버튼을 클릭하여 결과를 복사합니다.

## 입력/출력 예시
- **입력:** `안녕하세요, 월드!`
- **출력:** `{"encoded": "77yM7ZW877yM5LiW5Lqs", "decoded": "안녕하세요, 월드!"}`

## 계산 방식이나 적용 범위
UTF-8 텍스트를 Base64 또는 URL 구성 요소로 변환합니다. 모든 글자, 숫자, 기호 등을 처리할 수 있습니다.

## Tailwind CDN 연결 조건
Tailwind CDN은 `https://cdn.jsdelivr.net/npm/@tailwindcss/browser@4`에서 제공됩니다.
