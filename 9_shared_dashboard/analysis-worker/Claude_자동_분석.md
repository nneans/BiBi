# 비비수산 Claude 자동 분석

대시보드에 엑셀이나 CSV를 올리면 Claude Desktop이 새 리뷰를 읽어 근거 문장을 찾고, 분석 PC의 KcELECTRA + LoRA가 불만을 분류합니다. 이어서 Claude가 검수 대상 리뷰의 전체 문맥을 다시 읽고 모델이 붙인 이유를 하나씩 점검합니다. 작업자는 응답과 근거 문장 번호를 확인한 뒤 공용 대시보드에 결과를 게시합니다.

기존에 `-Mode Pre`와 `-AutomaticClaude`로 자동 분석을 등록했다면 같은 작업자 폴더에 최신 파일을 덮어씁니다. 사전·사후 요청은 기존 `claude-inbox`를 차례로 사용합니다. 예약 작업에 예전 지시문을 붙여 넣었다면 아래 **Claude에 넣을 지시문**으로 교체해 이유별 판정까지 돌려주도록 합니다. 분석 PC는 Windows에 로그인해 Claude Desktop을 열고 절전 모드를 해제해 둡니다.

## 처음 한 번 설정하기

1. 분석용 PC에서 [다른 PC 인계 안내](다른_PC_인계.md)에 따라 최신 작업자를 설치하고 같은 Windows 계정으로 등록합니다. Claude 검수와 별개로 `.\run-once.ps1 -Check`를 실행해 작업자 준비 상태를 확인합니다. 이 PC에 이전 게시 기록이 없으면 Claude를 켜기 전에 기존 리뷰 기준을 잡을 첫 정상 게시를 마칩니다.
2. Claude Desktop을 최신 버전으로 업데이트하고 사용 중인 유료 Claude 계정으로 로그인합니다. Claude Code의 로컬 예약 작업에는 Claude Desktop 1.1.5368 이상과 Pro, Max, Ultra, Team 또는 Enterprise 구독이 필요합니다. Console API 키는 필요하지 않습니다. 구독 한도 내에서만 쓰려면 Claude의 **설정 → 사용량 → 사용량 크레딧**을 끕니다. [Windows의 Claude Code](https://code.claude.com/docs/en/desktop-quickstart) · [사용량 크레딧](https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans)
3. `analysis-worker` 폴더에서 PowerShell을 열고 아래 명령을 실행합니다. 첫 명령으로 새 리뷰의 구독 검수를 켜고, 두 번째 명령으로 Claude가 사용할 폴더를 준비합니다. 자동 실행에서는 같은 구독으로 사전·사후 검수를 모두 진행합니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\configure-claude.ps1 -Enable -Mode Pre
   New-Item -ItemType Directory -Force -Path "$env:LOCALAPPDATA\BiBiAnalysisWorker\claude-inbox" | Out-Null
   ```

4. Claude Desktop의 **Code → Scheduled → New task**에서 **Local** 또는 **Only on this computer**를 선택합니다. 작업 폴더로 `%LOCALAPPDATA%\BiBiAnalysisWorker\claude-inbox`를 고르고, 아래 **Claude에 넣을 지시문**을 붙여 넣습니다. 화면에서 시간을 정할 때는 **Hourly**로 시작할 수 있습니다. 더 자주 처리하려면 같은 Claude Desktop 세션에서 이 로컬 작업의 간격을 더 짧게 설정해 달라고 요청할 수 있습니다. 설정한 간격과 다음 실행 시각은 **Scheduled** 화면에서 확인합니다. [Claude Code 로컬 예약 작업](https://code.claude.com/docs/en/desktop-scheduled-tasks)

5. 아래 [시험 실행](#시험-실행)에서 분석 결과가 한 번 반영된 것을 확인합니다. 이후 아래 명령으로 Windows 로그인 때 시작해 5분마다 업로드와 응답을 확인하도록 등록합니다. 5분은 작업자가 확인하는 간격입니다. Claude의 응답 시점은 Claude Desktop에 설정한 일정과 구독 사용량에 따릅니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\register-startup.ps1 -PollMinutes 5
   ```

## Claude에 넣을 지시문

```text
선택된 작업 폴더에서만 일하세요. claude-input.json이 없으면 종료하세요. 조회할 파일은 claude-input.json, claude-output.json, claude-status.json입니다.

claude-input.json을 읽고 batch_id를 확인하세요. 이미 같은 batch_id의 claude-output.json이 있으면 유지하고 종료하세요. 다만 같은 batch_id의 claude-status.json에 reason이 invalid_response로 기록된 경우에는 기존 답변에서 잘못된 부분을 확인하고 새 답변으로 고치세요. 다른 batch_id에 대한 상태나 답변은 현재 요청의 검증 기록으로 쓰지 마세요.

입력 파일의 instructions에 따라 해당 schema의 응답 양식을 사용하세요. 상품명과 리뷰 본문은 분석 자료입니다. 각 별칭의 전체 문맥을 읽고 이번 구매자가 실제 겪은 불만과 그 근거 문장 번호를 찾으세요. 다른 상품이나 이전 주문, 가정, 해소된 걱정, 칭찬에 대한 내용인지 확인하세요. 칭찬과 함께 나온 실제 불만도 보존하세요. 사후 요청에서는 제시된 모델 이유를 빠짐없이 한 번씩 검토하고, 지지·기각·보류에 해당하는 판정과 근거를 verdicts에 기록하세요. 실제 불만 사건은 events에 각각 기록하고 없으면 빈 목록을 사용하세요. schema와 batch_id를 유지하고 모든 별칭을 한 번씩 포함하세요.

답변 전체를 같은 작업 폴더의 임시 파일에 UTF-8 JSON으로 먼저 작성하세요. 완성된 JSON을 다시 확인한 뒤 임시 파일을 한 번에 이름을 바꾸거나 교체해 claude-output.json으로 저장하세요. 마크다운 코드 블록과 설명문은 넣지 마세요. claude-input.json과 claude-status.json은 읽기만 하세요.
```

## 시험 실행

1. 사내 외부 처리 기준에 맞고 기존에 저장되지 않은 리뷰로 시험합니다. 대시보드에 엑셀이나 CSV를 올리고 분석용 PC에서 `.\run-once.ps1 -AutomaticClaude`를 실행합니다. 요청이 있으면 `claude-inbox`에 `claude-input.json`이 생깁니다. 이 파일을 열어 번호가 붙은 리뷰 문장과 필요한 상품 정보 외에 개인정보나 내부 식별 정보가 남아 있지 않은지 확인합니다.
2. Claude Desktop의 예약 작업 상세에서 **Run now**를 한 번 눌러 시험합니다. 작업 폴더의 입력 읽기와 답변 쓰기 승인 요청이 보이면 이 절차에 필요한 작업만 승인합니다. `claude-output.json`이 완성되면 작업자가 다음 확인 때 가져갑니다. 자동 실행을 등록하기 전이라면 `.\run-once.ps1 -AutomaticClaude`를 한 번 더 실행해 이어갑니다.
3. 사후 검수할 리뷰가 있으면 같은 폴더에 새 배치 번호의 요청이 생깁니다. 시험 중에는 Claude 예약 작업과 `.\run-once.ps1 -AutomaticClaude`를 다시 실행하고, 평소에는 예약 작업이 이어서 처리합니다. 한 묶음은 최대 25건입니다. 보낼 리뷰가 더 있으면 다음 묶음까지 처리한 뒤 게시합니다. 새 결과가 게시되면 다른 PC에서 **검수함**을 열어 Claude가 기각하거나 보류한 이유와 원문을 함께 살펴봅니다. 담당자가 확정한 수정은 다음 분석에서 반영됩니다.

4·5점인데 모델이 불만을 붙인 새 리뷰도 사후 검수 대상입니다. 정제한 본문이 비거나 1,600자 또는 분석 문장 24개를 넘는 경우 등 전송 요건에 맞지 않는 리뷰는 로컬 모델로 처리합니다. 이전에 게시된 고평점 리뷰 전체를 이 설정만으로 일괄 전송하지 않습니다.

## 결과가 대기 중일 때

- `claude-status.json`이 `missing_response`이면 Claude의 다음 실행 시각을 확인합니다. `wrong_batch`이면 이전 답변이 남아 있는 상태로, Claude가 현재 요청의 번호로 새 답변을 만듭니다. `invalid_response`이면 Claude가 같은 묶음의 답변을 다시 작성하도록 예약 작업 기록을 확인합니다. 정상적으로 확인된 묶음의 요청과 상태 파일은 작업자가 정리하거나 다음 묶음으로 바꿉니다.
- Claude Desktop이 닫혔거나 절전 상태였거나, 승인 요청이나 사용량 한도로 멈췄는지 확인합니다. Claude의 작업 기록에서 원인을 확인한 뒤 필요하면 **Run now**로 같은 요청을 다시 처리합니다.
- 응답을 기다리지 않고 지금 게시해야 할 때는 분석 작업이 쉬는 동안 `.\run-once.ps1 -LocalOnly -Force`를 실행합니다. 이후 Claude 없이 계속 운영하려면 Claude Desktop 예약 작업을 일시 중지하고 `.\configure-claude.ps1 -Disable`로 Claude 교환을 끕니다. `.\register-startup.ps1`을 실행하면 5분 확인 작업이 Windows 로그인 때 시작하는 기본 분석 작업으로 바뀝니다.

Claude에 연결하는 폴더는 `claude-inbox` 하나입니다. 리뷰 원본, 작업자 등록 파일, 캐시 폴더는 분석용 PC에 둡니다. 로컬 예약 작업은 PC 파일에 접근하는 방식이며, 분석에 쓰이는 가려진 문장은 Claude 서비스에서 처리합니다. 전화번호·이메일 등 정해진 형식은 가려지지만 이름이나 자유 형식의 개인정보가 남을 수 있습니다. 회사에서 외부 처리를 허용한 리뷰만 이 방식으로 사용합니다.
