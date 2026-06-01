// CloudFront Functions Basic Auth
// 변경 시 AWS 콘솔 또는 CLI로 재배포 필요

var USER = 'admin';
var PASS = 'CHANGEME_ROTATED_SECRET';

/** viewer-request 이벤트에서 Basic Auth 헤더를 검증한다.
 * @param {Object} event - CloudFront viewer-request 이벤트
 * @returns {Object} 인증 성공 시 원래 request, 실패 시 401 응답
 */
function handler(event) {
    var request = event.request;
    var headers = request.headers;

    var authHeader = headers['authorization'] ? headers['authorization'].value : '';
    var expected = 'Basic ' + b64encode(USER + ':' + PASS);

    if (authHeader === expected) {
        return request;
    }

    return {
        statusCode: 401,
        statusDescription: 'Unauthorized',
        headers: {
            'www-authenticate': { value: 'Basic realm="Incident Autopsy"' },
        },
    };
}

/** Base64 인코딩 (CloudFront Functions 런타임용) */
function b64encode(str) {
    var chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=';
    var out = '';
    for (var i = 0; i < str.length; ) {
        var c1 = str.charCodeAt(i++);
        var c2 = str.charCodeAt(i++);
        var c3 = str.charCodeAt(i++);
        out += chars[c1 >> 2];
        out += chars[((c1 & 3) << 4) | (c2 >> 4)];
        out += isNaN(c2) ? '=' : chars[((c2 & 15) << 2) | (c3 >> 6)];
        out += isNaN(c3) ? '=' : chars[c3 & 63];
    }
    return out;
}
