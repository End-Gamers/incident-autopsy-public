'use strict';

// Basic Auth 인증 정보 (변경 시 Lambda 재배포 필요)
const AUTH_USER = 'admin';
const AUTH_PASS = 'CHANGEME_ROTATED_SECRET';

const ENCODED = Buffer.from(`${AUTH_USER}:${AUTH_PASS}`).toString('base64');
const AUTH_HEADER = `Basic ${ENCODED}`;

/** CloudFront viewer-request 이벤트를 가로채어 Basic Auth를 검증한다.
 * @param {Object} event - CloudFront viewer-request 이벤트
 * @returns {Object} 인증 성공 시 원래 request, 실패 시 401 응답
 */
exports.handler = async (event) => {
    const request = event.Records[0].cf.request;
    const headers = request.headers;

    const authHeader = headers['authorization']?.[0]?.value;

    if (authHeader === AUTH_HEADER) {
        return request;
    }

    // 인증 실패 시 브라우저에 로그인 팝업 요청
    return {
        status: '401',
        statusDescription: 'Unauthorized',
        headers: {
            'www-authenticate': [{ key: 'WWW-Authenticate', value: 'Basic realm="Incident Autopsy"' }],
            'content-type': [{ key: 'Content-Type', value: 'text/plain' }],
        },
        body: 'Unauthorized',
    };
};
