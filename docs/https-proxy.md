# Nginx HTTPS 프록시 배포

외부 사용자에게 신청 화면 `/?connect=1`, 신청 상태 조회·토큰 수령, 읽기 API와 `/mcp`를 제공합니다. 관리자 로그인·신청 검토·사전 편집과 기타 관리 API는 허용한 내부망이나 VPN에서 접근합니다. 같은 신청 경로의 `POST`는 공개 신청에, `GET`은 관리자 목록에 사용됩니다. 외부 요청의 웹 세션 쿠키는 업스트림으로 전달하지 않으며, 공개 조회에 발급받은 Bearer 토큰을 사용할 수 있습니다.

## 설정

1. 앱의 `PUBLIC_URL`을 브라우저에서 여는 공개 주소로 지정합니다. 표준 443 포트에서는 `https://standards.example.org` 형식을 사용합니다. 공개 URL에 하위 경로를 붙이면 현재 웹 경로와 Origin 검사가 맞지 않습니다.
2. 신뢰할 수 있는 인증서 체인 `fullchain.pem`과 개인키 `privkey.pem`을 프록시 서버의 전용 디렉터리에 둡니다.
3. [허용망 예제](../deploy/nginx/admin-networks.example.conf)를 복사하고 관리자 VPN이나 내부망의 실제 CIDR만 `CIDR 1;` 형식으로 추가합니다. 허용망이 비어 있으면 관리자 요청은 모두 차단됩니다. 제한은 프록시가 관찰한 접속 IP를 사용합니다. 앞에 로드밸런서가 있다면 신뢰할 수 있는 장비의 주소에 한해 원격 IP 복원 설정을 별도로 적용해야 합니다.
4. 앱과 프록시가 같은 Linux 서버라면 업스트림 기본값 `127.0.0.1:8000`을 사용합니다. 프록시가 별도 서버에 있으면 사설 연결이나 암호화된 터널을 구성하고 `STANDARDS_UPSTREAM`을 그 연결의 `호스트:포트`로 지정합니다. 방화벽에서 앱 포트에는 프록시만 접근하도록 합니다. 공개 포트는 프록시의 443으로 제한합니다.

```sh
export STANDARDS_SERVER_NAME=standards.example.org
export STANDARDS_BIND=0.0.0.0
export STANDARDS_TLS_DIR=/etc/standards/tls
export STANDARDS_ADMIN_NETWORKS_FILE=/etc/standards/admin-networks.conf
docker compose -f deploy/nginx/compose.yaml up -d
docker compose -f deploy/nginx/compose.yaml exec proxy nginx -t
```

`STANDARDS_BIND`를 생략하면 프록시는 루프백에서만 수신합니다. 인증서 교체 후 `nginx -t`가 통과하면 같은 컨테이너에서 `nginx -s reload`를 실행합니다. 프록시는 원본 MCP·CSRF 헤더를 전달하며 MCP 응답 버퍼링과 프록시 캐시를 끕니다. 접근 로그에는 경로, 메서드, 상태와 처리 시간을 남깁니다. 인증 헤더, 쿠키, 요청 본문과 쿼리 문자열은 접근 로그에서 제외합니다.

## 요청 제한

| 경로 | 접속 IP당 평균 허용량 | 순간 초과 허용량 |
| --- | --- | --- |
| `POST /api/v1/login` | 분당 6회 | 4회 |
| `POST /api/v1/mcp-access/requests` | 분당 3회 | 2회 |
| `POST /api/v1/mcp-access/status` | 분당 30회 | 10회 |
| `POST /api/v1/mcp-access/claim` | 분당 6회 | 4회 |
| `/mcp` | 초당 10회 | 20회 |

경로마다 제한이 독립적으로 적용됩니다. 한도를 초과하면 JSON 오류와 함께 HTTP `429` 및 `Retry-After`가 반환됩니다. 관리자 허용망 밖의 로그인 요청은 횟수에 관계없이 `403`입니다. NAT를 공유하는 사용자는 동일 IP의 제한을 공유하므로 운영 트래픽을 확인한 뒤 평균 요청량을 조정합니다.

## 검증

[HTTPS 통합 테스트](../tests/proxy_https_smoke.py)는 임시 SQLite 사전, 테스트용 관리자 계정과 TLS 인증서를 사용하는 루프백 배포 전용입니다. 프록시의 허용망을 `127.0.0.2/32`로 지정하면 테스트가 `127.0.0.2`와 `127.0.0.3`에서 각각 내부·외부 요청을 보냅니다. `PROXY_SMOKE_PASSWORD`에 해당 임시 계정의 비밀번호를 지정해 `python tests/proxy_https_smoke.py <HTTPS 포트> <테스트 인증서>`를 실행합니다.
