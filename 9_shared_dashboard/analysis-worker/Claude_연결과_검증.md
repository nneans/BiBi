# 비비수산 Claude 웹 연결

분석용 PC의 KcELECTRA + LoRA가 먼저 리뷰를 분류합니다. Claude는 선별한 리뷰의 전체 문맥을 읽고 모델이 붙인 불만 이유별로 근거를 확인합니다. 검수함에서 담당자가 오탐이나 이유 수정을 확정하면 다음 분석에 반영됩니다. 이 안내는 일반 Claude 구독으로 파일을 주고받는 수동 사후 검수 절차입니다. 파일 전달을 자동화하려면 [Claude 자동 분석](Claude_자동_분석.md)을 따릅니다.

## 분석용 PC에서 한 번 켜기

기존 분석용 PC에서는 평소 실행하던 `analysis-worker` 폴더에 새 작업자 파일을 둡니다. 새 PC는 [다른 PC 인계 안내](다른_PC_인계.md)에 따라 모델과 대시보드 작업자 등록을 먼저 마칩니다. 설치 폴더에서 평소 작업을 실행하던 Windows 계정으로 PowerShell을 엽니다.

```powershell
powershell -ExecutionPolicy Bypass -File .\configure-claude.ps1 -Enable
```

기본값은 모델 분류 후 한 묶음에 최대 25건을 확인합니다. 4·5점인데 모델이 불만으로 분류한 리뷰와, 여러 불만 중 이유가 빠졌거나 판정이 엇갈린 리뷰를 검토합니다. 묶음당 최대 10건으로 줄이려면 같은 명령 끝에 `-BatchSize 10`을 붙입니다.

이미 게시된 리뷰가 새 요청에 다시 섞이지 않도록 선별합니다. 새로 들어온 한달사용 후기를 확인할 때는 그 후기 본문을 보냅니다. 기존 사전 검수는 별도 검증 환경에서 `-Mode Pre`를 지정해 비교할 수 있습니다.

이 PC에서 처음 켰고 이전 게시 기록이 없다면 새 리뷰를 받기 전에 수동 실행으로 기준을 만들어 둡니다. 처리할 작업이 없어 게시가 대기 상태라면 첫 정상 게시에 포함된 리뷰가 기준이 되고, 이후 추가 리뷰부터 Claude 웹 요청 후보를 선별합니다.

## 새 리뷰가 올라올 때

1. 분석용 PC에서 작업을 실행합니다. 모델이 먼저 분류하고 검수가 필요한 리뷰가 있으면 요청 파일을 만듭니다. 기본 교환 폴더는 `%LOCALAPPDATA%\BiBiAnalysisWorker\claude-post-review`입니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run-once.ps1
   explorer.exe "$env:LOCALAPPDATA\BiBiAnalysisWorker\claude-post-review"
   ```

2. `claude-input.json`을 열어 공유할 내용을 확인합니다. Claude 웹에서 새 대화를 열고 이 파일을 첨부한 다음 **첨부 파일의 instructions에 따라 claude-output.json 파일로만 답해주세요.** 라고 요청합니다. Claude는 JSON 파일 첨부를 지원합니다. [Claude 웹](https://claude.ai), [Anthropic의 파일 첨부 안내](https://support.claude.com/en/articles/8241126-upload-files-to-claude)
3. Claude가 만든 JSON을 같은 폴더에 **`claude-output.json`** 이름으로 저장합니다. 파일이 생성된 경우 다운로드해서 이름을 맞춥니다. 답변창에 JSON이 표시되면 코드 블록 안의 JSON 부분을 메모장에 복사한 뒤, 파일 형식을 **모든 파일**로 고르고 UTF-8로 저장합니다. 요청과 같은 배치 번호와 모든 리뷰 별칭이 필요합니다.
4. 아래 명령을 실행합니다. 작업자는 배치 번호, 모델 이유별 판정과 근거 문장 번호를 확인합니다. 다음 묶음이 생기면 2~4단계를 반복합니다. 게시가 끝나면 공용 대시보드의 검수함에서 후보를 확인합니다. 원문과 이유를 대조해 확정한 수정은 다음 분석에서 반영됩니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run-once.ps1 -Force
   ```

## 응답이 늦거나 검증을 통과하지 않을 때

- 올바른 응답이 들어올 때까지 새 결과의 게시가 대기합니다. 작업자 실행 결과에 파일이 없거나 배치 번호·응답 형식이 맞지 않는 경우가 표시됩니다. 파일 이름과 같은 배치의 요청인지 확인하고, 응답을 다시 받아 같은 이름으로 저장한 뒤 `-Force`로 실행합니다.
- 지금 바로 게시해야 하면 다음 명령을 사용합니다. 해당 실행은 로컬 모델로 바로 게시하며, 그때 게시된 리뷰는 다음 정기 실행에서 새 리뷰로 다시 선별되지 않습니다.

  ```powershell
  powershell -ExecutionPolicy Bypass -File .\run-once.ps1 -LocalOnly -Force
  ```

- 이후에도 로컬 분석만 사용하려면 `powershell -ExecutionPolicy Bypass -File .\configure-claude.ps1 -Disable`로 파일 교환을 끕니다.

## 공유하는 자료와 검증 범위

첨부할 파일은 교환 폴더의 `claude-input.json` 하나입니다. 배치 안에서만 쓰는 별칭, 문장 번호, 정제한 리뷰 문장, 상품명과 점검할 모델 불만 이유가 들어 있습니다. 전화번호, 이메일, URL, 정해진 형식의 주소·주문번호·계좌번호 등을 작업자가 가립니다. 이름과 자유 형식의 개인정보가 남을 수 있으므로 사내 외부 처리 기준에 따라 업로드 전에 내용을 확인합니다. 비교 보고서, 원본 리뷰 파일, 등록 토큰과 교환 폴더의 `.state`는 분석용 PC에서 관리합니다.

사후 검수는 ‘녹아 오면 불편한데 이번에는 잘 왔다’처럼 문제가 가정에만 있는지, ‘지퍼백이 닫히지 않는다’처럼 불만은 맞아도 포장 문제가 조리 결과로 잘못 분류됐는지 구분합니다. ‘순살인데 뼈가 있었다’처럼 실제로 겪은 구체적인 문제는 별점이 높아도 불만으로 남깁니다.
