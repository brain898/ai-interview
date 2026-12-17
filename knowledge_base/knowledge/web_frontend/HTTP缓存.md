## HTTP 缓存

### 核心讲解

- 「强缓存」通常指缓存响应仍新鲜且策略允许时直接复用。例如 `Cache-Control: max-age=60` 指定新鲜期，`Expires` 提供绝对到期时间。适用的 `max-age` 优先于 `Expires`。
- 「协商缓存」指复用前向服务器验证已存响应。客户端用 `If-None-Match` 传原来的 `ETag`，或用 `If-Modified-Since` 传原来的 `Last-Modified`。两者同时存在时优先评估 `If-None-Match`。对于未改动的 GET 表示，服务器可回 304，客户端复用缓存正文并按响应更新缓存元数据。已改变时通常回 200 和新正文。 [RFC 9111 HTTP 缓存](https://www.rfc-editor.org/rfc/rfc9111.html) · [RFC 9110 验证器](https://www.rfc-editor.org/rfc/rfc9110.html#name-validators)
- `Last-Modified` 的 HTTP 日期精确到秒，短时间内多次修改可能共用时间戳。服务器可以用版本号或内容指纹构造 `ETag`，对当前表示做更细的校验。

### 常见误区

- `no-cache` 允许存储，但复用前要验证。缓存的存储限制使用 `no-store`。
- 收到 304 说明发过网络请求，且已有正文可以复用。新鲜缓存直接命中时不需要此次验证请求。

### 优秀回答范例

第一次请求收到正文、`Cache-Control: max-age=60` 和 `ETag: "v1"`。在新鲜期内，策略允许时直接用本地副本。到期发送 `If-None-Match: "v1"`，若服务器判断未修改，回 304 并继续用旧正文。如果只有 `Last-Modified`，则可用 `If-Modified-Since`。ETag 可以区分同一秒内发生的版本变化。

### 打分要点

- 主问需区分新鲜期内直接复用和通过条件请求验证，能解释 `max-age` 与 `Expires` 的关系。
- 主问需配对两组条件请求头和验证器，说清 304 与 200 各如何处理。
- ETag 追问需说明时间粒度限制和表示标识的优势，能指出两个条件同时存在时的优先级。
