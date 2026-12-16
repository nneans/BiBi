# 비비수산 분석용 PC 인계

새 분석 PC는 기존 Supabase 프로젝트에서 누적 리뷰를 읽고, 결과를 같은 공용 대시보드에 게시합니다.

## 소스와 접근 권한

- 작업자 프로그램은 비공개 저장소 [BibiInovation/Naver-review-dashboard](https://github.com/BibiInovation/Naver-review-dashboard)의 `analysis-worker` 폴더에 있습니다. 인계받는 사람은 이 저장소에 접근할 수 있어야 합니다.
- 분석에 필요한 기준 데이터와 고정 모델은 별도 저장소 [nneans/BiBi](https://github.com/nneans/BiBi)에 있습니다. 해당 저장소와 Git LFS에 접근 권한을 받아 [모델·Python 설치 순서](README.txt)의 고정 커밋, LFS 파일, KURE 준비 절차를 따릅니다.

## 사용하는 PC에 맞춰 준비하기

**이미 등록된 PC**에서는 분석 작업이 끝난 뒤 최신 ZIP을 별도 폴더에 풉니다. 압축 안의 `비비수산_일일AI분석` 폴더에 있는 프로그램 파일을 기존 작업자 폴더에 덮어쓰고, 그 위치에서 `.\run-once.ps1 -Check`를 실행합니다. 같은 Windows 계정과 설치 경로를 쓰면 등록 정보, 예약 작업과 캐시를 이어서 사용합니다. Git으로 설치했다면 기존 저장소에서 `git pull --ff-only`를 실행합니다.

**새 PC나 새 Windows 계정**에서는 최신 작업자 ZIP을 내려받아 영구 폴더에 풉니다. 압축 안의 `비비수산_일일AI분석` 폴더에서 PowerShell을 엽니다. Git으로 받았다면 저장소의 `analysis-worker` 폴더를 사용합니다. [인계용 작업자 ZIP](https://github.com/BibiInovation/Naver-review-dashboard/blob/main/handoff/analysis-worker.zip)

Git으로 업데이트를 받으려면 아래 명령으로 프로그램을 받을 수 있습니다. 그다음 [모델·Python 설치 순서](README.txt)와 [관리자 연결 순서](관리자_연결순서.txt)를 진행합니다. PC 교체에서 서버 토큰을 재발급해야 하는지 사이트 관리자에게 확인합니다.

```powershell
$checkout = Join-Path $env:USERPROFILE 'Documents\Naver-review-dashboard'
git clone https://github.com/BibiInovation/Naver-review-dashboard.git $checkout
Set-Location (Join-Path $checkout 'analysis-worker')
```

`configure.ps1`이 요청하는 대시보드 작업자 토큰은 실행할 PC의 보안 입력창에 입력합니다. Windows DPAPI로 보호된 등록 파일은 PC와 Windows 계정에 묶이므로 새 PC에서는 다시 등록합니다. 등록 파일과 리뷰 캐시는 분석용 PC에서만 관리합니다.

회사 호스팅 주소가 확정된 뒤 새 PC를 연결할 때는 [모델·Python 설치 순서](README.txt)에서 설정한 `$repo`, `$python`을 사용하고, `-ApiUrl`에는 회사에서 안내한 HTTPS 주소를 입력합니다.

```powershell
$siteOrigin = Read-Host '회사 대시보드 HTTPS 주소'
.\configure.ps1 -RepoPath $repo -PythonPath $python -ApiUrl $siteOrigin
```

Claude 구독을 쓰려면 [Claude 웹 연결 안내](Claude_연결과_검증.md)에 따라 교환 기능을 켭니다. 모델 분류가 끝나 검수할 리뷰가 선별되면 담당자가 Claude 웹에 요청 JSON을 첨부하고 응답 파일을 가져옵니다. 기존 웹 연동을 켜 둔 PC는 새 작업자를 설치하면 사후 검수로 전환합니다.

```powershell
powershell -ExecutionPolicy Bypass -File .\configure-claude.ps1 -Enable
```

파일을 손으로 주고받지 않으려면 [Claude 자동 분석 안내](Claude_자동_분석.md)에 따라 Claude Desktop 로컬 예약 작업을 설정합니다. 새 업로드에 대해 Claude 사전 검수, KcELECTRA + LoRA 분류, 모델 이유별 Claude 사후 검수를 차례로 실행합니다. 기존 자동 분석 PC는 최신 작업자 파일을 같은 위치에 덮어쓰고 Claude 예약 작업의 지시문을 최신 안내와 맞춥니다. 기존 `claude-inbox`와 Windows 예약 작업을 계속 사용합니다.

## 게시 확인 후 교체하기

운영하던 분석 PC를 교체하면 미확정 Claude 검수 후보도 옮깁니다. 기존 분석이 끝난 뒤 기존 PC의 `config.json`에 지정된 `cache_dir` 아래에서 `pipeline\hybrid\post-review-suggestions.json`을 찾습니다. 파일이 있으면 사내 인계 경로를 사용해 새 PC의 `cache_dir` 아래 같은 위치로 복사한 다음 첫 분석을 실행합니다. 이 파일은 담당자가 관리하는 비공개 상태이므로 배포용 ZIP에는 넣지 않습니다.

새 PC에서 먼저 아래 명령을 실행합니다. 모델 파일, Python 환경, 장치 설정, 캐시 쓰기 권한과 Windows 토큰 파일을 확인합니다. 대시보드에 처리할 리뷰가 없어도 실행할 수 있습니다.

~~~powershell
.\run-once.ps1 -Check
~~~

기존 PC에서 실행 중인 작업이 끝난 뒤 새 PC의 `analysis-worker` 폴더에서 먼저 수동 실행합니다. 새 PC에 게시 기록이 없다면 새 리뷰를 받기 전에 한 번 실행해 기준 데이터를 잡는 편이 좋습니다.

```powershell
.\run-once.ps1
```

수동 웹 파일 교환을 사용한다면 Claude 요청 파일이 만들어질 때 [웹 파일 교환 순서](Claude_연결과_검증.md)를 끝내고 `run-once.ps1 -Force`로 이어갑니다. 다른 PC에서 공용 대시보드를 열어 마지막 반영 시각이 갱신되고 AI 분석, 지도, 속성, 키워드가 열리는지 확인합니다. 처리할 작업이 없어 새 PC의 첫 게시가 대기 상태라면 다음 정상 게시가 기준이 되고, 그다음 추가 리뷰부터 Claude 웹 요청 후보를 선별합니다.

새 PC 게시를 확인한 뒤 기존 PC의 자동 작업을 해제합니다. 아래 기본 등록은 해당 사용자가 Windows에 로그인할 때 작업을 시작합니다. Claude 자동 분석을 사용하는 PC는 [자동 분석 안내](Claude_자동_분석.md)의 5분 확인 설정으로 등록합니다.

```powershell
# 기존 PC의 analysis-worker 폴더
.\unregister-startup.ps1

# 새 PC의 analysis-worker 폴더
.\register-startup.ps1
```

## 승인된 검수 리뷰를 추가 학습에 사용하기

회사 대시보드에서 `크기·중량·수량`의 세부 유형을 선택해 검수하면, 최신 ZIP을 설치한 분석 PC가 승인된 원문 근거와 유형을 다음 분석에 반영합니다. 기존 분석 PC는 실행 중인 작업을 마친 뒤 최신 ZIP의 프로그램을 같은 경로에 덮어쓰고 `.\run-once.ps1 -Check`로 연결을 확인합니다.

속성별 비교의 세부 유형은 실제 모델이 크기·중량·수량으로 판단한 근거에서 확인한 구매 건수입니다. 한 구매에 두 가지 이상의 근거가 있으면 각 유형에 함께 표시됩니다. 기존 승인 내용과 모델의 13개 학습 속성은 유지되며, 승인한 세부 이유는 원문 근거별로 보존됩니다.

최신 대시보드에서 검수한 리뷰를 승인한 뒤 [검수 리뷰 추가 학습 안내](검수리뷰_추가학습.md)에 따라 자료를 확인하고 별도 후보 모델을 학습할 수 있습니다. 작업자 연결 토큰이 등록된 PC에서 실행합니다. 후보 모델과 검증 자료는 그 PC의 개인 캐시 아래에 저장됩니다.

## 4·5점 리뷰의 AI 불만 확인

최신 ZIP으로 분석 PC를 설치하거나 업데이트하면, 다음 분석이 게시된 뒤 대시보드에서 4·5점 리뷰 중 AI가 불만으로 분류한 리뷰와 그 원문을 볼 수 있습니다. 엑셀을 올린 직후에는 직전에 게시된 분석 결과가 표시됩니다. 검수함에서 승인한 불만 제외·이유 변경도 해당 리뷰를 다시 분석해 게시하면 반영됩니다.

같은 리뷰에서 같은 이유가 여러 번 나와도 그 이유에는 한 건으로 집계합니다. 여러 이유가 있으면 각 이유에 한 건씩 표시되므로 이유별 건수의 합은 전체 불만 리뷰 수보다 클 수 있습니다.

## 이미 등록된 PC에서 대시보드 주소 바꾸기

1. 대시보드 담당자에게 새 HTTPS 주소와 같은 작업자 토큰을 계속 사용할 수 있는지 확인합니다. Windows 작업 스케줄러에서 현재 분석이 끝난 뒤 `BiBiReviewDailyAnalysis`를 일시적으로 사용 안 함으로 설정합니다.
2. 기존에 작업을 등록한 Windows 사용자로, 설정 파일을 같은 로컬 폴더에 복사해 복구본을 보관합니다. 기본 설정은 아래 명령으로 엽니다. 사용자 지정 위치에 등록했다면 작업 스케줄러의 `-ConfigPath`에 표시된 파일을 엽니다.

   ```powershell
   notepad.exe (Join-Path $env:LOCALAPPDATA 'BiBiAnalysisWorker\config.json')
   ```

3. `api_url` 값만 회사가 안내한 HTTPS 주소로 바꾸고 따옴표와 나머지 설정을 유지합니다. 주소에는 `/api`나 화면 경로를 붙이지 않습니다. 이전 연결과 같은 작업자 토큰을 쓰는 경우 기존 Windows 사용자에 등록된 파일을 그대로 사용합니다. 토큰을 교체했다면 `configure.ps1 -ApiUrl`의 보안 입력창에서 다시 등록합니다.
4. `run-once.ps1 -Check`로 모델과 설정 파일을 확인합니다. 이 단계는 로컬 점검입니다. 이어서 예약 작업과 같은 설정으로 `run-once.ps1`을 실행하고, 회사 주소에서 새 분석 진행 상태와 반영 결과를 확인한 뒤 예약 작업을 다시 사용으로 바꿉니다. 복구하려면 같은 방식으로 이전 설정 파일을 사용합니다.
