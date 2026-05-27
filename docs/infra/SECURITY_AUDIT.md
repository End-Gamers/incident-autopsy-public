# 보안 취약점 감사 보고서

> 작성일: 2026-05-26
> 조사 범위: nginx, Redis, Python 패키지 (requirements.txt 전체)

---

## 용어 먼저 이해하기

| 용어 | 설명 |
|------|------|
| **CVE** | Common Vulnerabilities and Exposures. 전 세계 보안 취약점에 부여되는 고유 번호 (예: CVE-2026-42945) |
| **CVSS** | 취약점 심각도 점수. 0~10점이며 9.0 이상이 Critical |
| **RCE** | Remote Code Execution. 공격자가 서버에서 임의 코드를 원격으로 실행하는 것. 서버 완전 장악으로 이어짐 |
| **DoS** | Denial of Service. 서버를 과부하·충돌시켜 서비스를 중단시키는 공격 |
| **힙 버퍼 오버플로우** | 메모리(힙 영역)에서 허용 범위를 벗어나 데이터를 쓰는 버그. 공격자가 이를 이용해 실행 흐름을 바꿀 수 있음 |
| **Use-After-Free (UAF)** | 이미 해제(free)된 메모리를 다시 사용하는 버그. 공격자가 해제된 메모리를 악의적인 데이터로 채워 코드 실행을 유도함 |
| **OOB 읽기** | Out-Of-Bounds Read. 배열·버퍼 범위 밖의 메모리를 읽는 버그. 민감한 정보(키, 토큰 등)가 유출될 수 있음 |
| **PoC** | Proof of Concept. 취약점이 실제로 동작함을 증명하는 공격 코드. 공개되면 누구나 공격 가능해짐 |
| **ASLR** | 메모리 주소를 랜덤화해 공격을 어렵게 하는 OS 보안 기능. 비활성화된 환경에서는 RCE가 쉬워짐 |
| **ECC / ECDH** | 타원 곡선 암호(Elliptic Curve Cryptography). ECDH는 이를 이용한 키 교환 방식으로, SSL/TLS에서 널리 사용됨 |
| **서브그룹 공격** | ECC에서 잘못된 공개키 점을 주입해 비밀키를 역산하는 수학적 공격 기법 |

---

## 🔴 CRITICAL — 즉시 조치 필요

### 1. nginx CVE-2026-42945 "NGINX Rift" (CVSS 9.2)

| 항목 | 내용 |
|------|------|
| 유형 | 힙 버퍼 오버플로우 |
| 위치 | `ngx_http_rewrite_module` (URL 재작성 모듈) |
| 영향 버전 | nginx 0.6.27 ~ 1.30.0 **전체** (2008년부터 18년간 존재) |
| 공격 조건 | HTTP 요청 1건만 있으면 됨 — **인증 불필요, 누구나 가능** |
| 결과 | 서버 충돌(DoS) 또는 서버 완전 장악(RCE) |
| 현황 | PoC 코드 공개됨. **현재 실제 공격이 진행 중** |

**무슨 일이 일어나는가?**

nginx의 URL 재작성(`rewrite`) 기능에는 두 단계가 있습니다: ① URL 길이 계산, ② 실제 URL 복사.
문제는 ①단계에서 설정한 내부 플래그(`is_args`)가 ②단계로 잘못 넘어오는 것입니다.
이 때문에 `ngx_escape_uri` 함수가 실제 할당된 메모리 범위를 초과해서 데이터를 씁니다.

공격자는 이 버그를 트리거하는 HTTP 요청을 보내기만 하면 됩니다.
ASLR이 꺼진 서버(일부 컨테이너, 오래된 Linux 설정)에서는 RCE까지 이어집니다.

**이 프로젝트와의 관계**

EC2에 nginx + Certbot(HTTPS)으로 배포되어 있으며, CloudFront 뒤에서도 nginx가 동작합니다. 직접 영향을 받습니다.

**조치 방법**

```bash
# EC2에 SSH 접속 후 실행
sudo apt update
sudo apt upgrade nginx

# 버전 확인 (1.30.1 이상이어야 함)
nginx -v
```

즉시 업그레이드가 어려운 경우 임시 완화:
`rewrite` 지시어에서 unnamed 캡처 `(...)` 를 named 캡처 `(?P<name>...)` 로 교체.

---

### 2. Redis CVE-2025-49844 "RediShell" (CVSS 10.0 — 만점)

| 항목 | 내용 |
|------|------|
| 유형 | Use-After-Free (UAF) → RCE |
| 영향 버전 | Redis 8.2.1 이하 **전체** (2012년부터 13년간 존재) |
| 공격 조건 | Redis에 접속할 수 있는 인증된 사용자 |
| 결과 | 서버 완전 장악(RCE) |
| 현황 | Wiz 보안 연구팀 발견. 클라우드 환경 75%에 영향 |

**무슨 일이 일어나는가?**

Redis는 Lua 스크립트 실행을 지원합니다. 공격자가 특수하게 조작된 Lua 스크립트를 실행하면 Redis의 메모리 가비지 컬렉터(GC)를 오작동시켜, 이미 해제된 메모리 공간을 다시 참조하게 만들 수 있습니다(Use-After-Free). 공격자는 해제된 메모리를 악의적인 코드로 채워 서버를 장악합니다.

**이 프로젝트와의 관계**

`requirements.txt`에 `celery[redis]`, `redis==6.4.0`이 있고, Celery 워커와 브로커 통신에 Redis가 사용됩니다. EC2 서버에서 Redis가 실행 중이므로 직접 영향을 받습니다.

**조치 방법**

```bash
# EC2에 SSH 접속 후 현재 버전 확인
redis-server --version

# 패치된 버전으로 업그레이드 (해당 메이저 버전 기준)
# 6.x 사용 중 → 6.2.20
# 7.2.x 사용 중 → 7.2.11
# 7.4.x 사용 중 → 7.4.6
# 8.0.x 사용 중 → 8.0.4
# 8.2.x 사용 중 → 8.2.2
sudo apt update
sudo apt upgrade redis-server
```

---

## 🟠 HIGH — 빠른 조치 권장

### 3. Python `cryptography` 패키지 — CVE 3건 동시 해당

> `cryptography`는 이번에 AWS 자격증명 암호화를 위해 추가한 패키지입니다.
> **세 CVE 모두 `>=46.0.7` 업그레이드 하나로 해결됩니다.**

---

#### CVE-2026-26007 (CVSS 8.2) — 개인 키 유출

| 항목 | 내용 |
|------|------|
| 유형 | ECC 서브그룹 공격 |
| 영향 버전 | cryptography 46.0.5 미만 |
| 공격 조건 | ECDH 키 교환 과정에 개입할 수 있는 공격자 |
| 결과 | 서버의 TLS 개인 키 복원 가능 |

**무슨 일이 일어나는가?**

타원 곡선 암호(ECC)를 사용할 때, 공개키 포인트가 올바른 곡선 위의 점인지 검증하지 않습니다. 공격자가 의도적으로 비정상적인 곡선 부분군(subgroup)에 속하는 점을 공개키로 전송하면, 서버가 키 교환 과정에서 내부 연산값을 노출하게 됩니다. 이를 반복하면 수학적으로 서버의 개인 키를 역산할 수 있습니다. SECT 계열 곡선에서만 발생하며 다른 곡선 타입은 영향 없습니다.

---

#### CVE-2026-34073 — TLS 인증서 검증 우회

| 항목 | 내용 |
|------|------|
| 유형 | 인증서 체인 검증 로직 결함 |
| 영향 버전 | cryptography 46.0.6 미만 |
| 결과 | 가짜 인증서를 신뢰하게 만들 수 있음 |

**무슨 일이 일어나는가?**

인증서 체인 검증 시, DNS 이름 제약 조건(Name Constraints)을 자식 인증서의 SAN(Subject Alternative Names)에만 적용하고 실제 검증 중인 피어 이름에는 적용하지 않습니다. 이 때문에 중간 CA가 발급 범위를 벗어난 도메인에 대한 인증서를 발급해도 통과됩니다. 예를 들어, `example.com` 범위로 제한된 중간 CA가 `attacker.com`에 대한 인증서를 발급해도 신뢰됩니다.

---

#### CVE-2026-39892 — 버퍼 오버플로우로 정보 유출

| 항목 | 내용 |
|------|------|
| 유형 | Out-Of-Bounds Read (OOB) |
| 영향 버전 | cryptography 45.0.0 ~ 46.0.6 |
| 공격 조건 | 비연속 메모리 버퍼를 API에 전달할 수 있는 경우 |
| 결과 | 민감한 메모리 내용 유출 또는 크래시(DoS) |

**무슨 일이 일어나는가?**

Python의 버퍼 프로토콜은 연속된(contiguous) 메모리와 비연속된(non-contiguous) 메모리 모두를 지원합니다. `Hash.update(buf[::-1])` 처럼 역순 슬라이스를 전달하면 비연속 메모리 레이아웃이 생깁니다. cryptography 패키지가 이를 처리할 때 배열 범위를 초과해 읽어, 그 옆의 메모리(키, 토큰 등 민감 정보가 있을 수 있음)를 노출하거나 프로세스를 충돌시킬 수 있습니다.

---

**조치 (세 CVE 공통)**

`requirements.txt` 수정 — 이미 반영 완료:
```diff
- cryptography>=42.0.0
+ cryptography>=46.0.7
```

EC2 재배포 시 아래 명령 실행:
```bash
pip install --upgrade "cryptography>=46.0.7"
```

---

## 🟡 MEDIUM

### 4. `urllib3` CVE-2025-50182 (CVSS 5.3) — Open Redirect / SSRF

| 항목 | 내용 |
|------|------|
| 유형 | 리다이렉트 제어 불가 |
| 영향 버전 | urllib3 2.2.0 ~ 2.5.0 |
| 공격 환경 | Pyodide(브라우저·Node.js) 런타임에서만 재현 |
| 수정 버전 | urllib3 2.5.0 |

**무슨 일이 일어나는가?**

urllib3는 HTTP 리다이렉트를 따라갈지 말지를 `allow_redirects=False`로 제어할 수 있습니다. 그런데 Pyodide(Python을 브라우저에서 실행하는 환경)에서는 이 설정이 무시되고, 브라우저 자체 메커니즘이 리다이렉트를 처리합니다. 결과적으로 SSRF(서버가 의도하지 않은 내부 주소로 요청을 보내게 만드는 공격) 방어 로직이 우회될 수 있습니다.

**이 프로젝트와의 관계**

서버 사이드 Python 환경이므로 직접 영향은 없습니다. `boto3` → `botocore` → `urllib3` 의존성 체인에 포함되어 있으나, botocore가 아직 urllib3 2.5.0을 공식 지원하지 않아 upstream에서 해결을 기다리는 중입니다.

---

## 🟢 이상 없음

| 패키지 | 판정 | 비고 |
|--------|------|------|
| FastAPI / uvicorn | ✅ 이상 없음 | 발견된 CVE는 mlflow, n8n 등 타사 프레임워크의 통합 문제이며 FastAPI/uvicorn 자체의 결함이 아님 |
| boto3 / botocore | ✅ 이상 없음 | SDK 자체 CVE 없음. urllib3 의존성 문제는 upstream 해결 대기 중 |
| python-dotenv | ✅ 이상 없음 | 2025년 10월 악성 위장 패키지(`python-dotenv`를 사칭한 다른 패키지) 사례가 있었으나, 공식 PyPI에서 설치했다면 무관 |
| anthropic | ✅ 이상 없음 | — |
| openai | ✅ 이상 없음 | — |
| groq | ✅ 이상 없음 | — |
| google-generativeai | ✅ 이상 없음 | — |

---

## 조치 체크리스트

- [ ] **[즉시]** EC2 접속 → `sudo apt upgrade nginx` (목표: 1.30.1 이상)
- [ ] **[즉시]** EC2 접속 → `sudo apt upgrade redis-server` (현재 버전 확인 후 패치 버전으로)
- [x] **[완료]** `requirements.txt` `cryptography>=46.0.7`로 수정
- [ ] **[재배포 시]** EC2에서 `pip install --upgrade "cryptography>=46.0.7"` 실행
- [ ] **[추후]** botocore의 urllib3 2.5.0 지원 여부 추적

---

## 참고 출처

- [CVE-2026-42945 — The Hacker News](https://thehackernews.com/2026/05/nginx-cve-2026-42945-exploited-in-wild.html)
- [CVE-2026-42945 — Akamai 기술 분석](https://www.akamai.com/blog/security-research/nginx-critical-heap-buffer-overflow-cve-2026-42945)
- [CVE-2026-42945 — nginx 1.30.1 공식 패치 노트](https://securityonline.info/nginx-security-update-1-30-1-cve-2026-42945-rce-patch/)
- [CVE-2025-49844 — Redis 공식 보안 공지](https://redis.io/blog/security-advisory-cve-2025-49844/)
- [CVE-2025-49844 — Dark Reading (RediShell)](https://www.darkreading.com/cloud-security/patch-now-redishell-redis-rce)
- [CVE-2026-26007 — Python cryptography 개인 키 유출](https://securityonline.info/cve-2026-26007-python-cryptography-flaw-cvss-8-2-leaks-private-keys/)
- [CVE-2026-34073 — SentinelOne](https://www.sentinelone.com/vulnerability-database/cve-2026-34073/)
- [CVE-2026-39892 — SentinelOne](https://www.sentinelone.com/vulnerability-database/cve-2026-39892/)
- [CVE-2025-50182 — NVD](https://nvd.nist.gov/vuln/detail/CVE-2025-50182)