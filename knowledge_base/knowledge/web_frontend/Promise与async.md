## Promise 与 async

### 核心讲解

`async` 函数调用返回 Promise，普通返回值用于兑现，抛错会让返回的 Promise 拒绝。在 `try` 块内 `await` 拒绝的 Promise，拒绝原因会作为异常交给 `catch`。`await` 会挂起当前 async 函数，轮到对应的微任务时继续。 [MDN await](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Operators/await) · [MDN async function](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Statements/async_function)

独立请求可先同时启动，再 `await Promise.all([a, b])`。全部兑现时结果按输入顺序给出，有任意拒绝则聚合结果拒绝。允许局部失败时，用 `Promise.allSettled` 检查每项的 `status`、`value` 或 `reason`。`Promise.all` 自身不会取消已经启动的操作。 [MDN Promise.all](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/all) · [MDN allSettled](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled)

处理搜索结果乱序时，可以给每次请求一个递增标记，只允许最新请求提交状态。对于支持取消的请求，可再用 `AbortController` 取消旧请求，状态更新仍以标记为准。 [MDN AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController)

### 常见误区

若连续写 `await requestA(); await requestB()`，B 要到 A 完成后才启动。B 依赖 A 的结果时这正是所需顺序，独立任务则可先启动再聚合。`try` 块若只启动异步调用且未等待，后续拒绝需由相应 Promise 的处理链处理。

### 优秀回答范例

我先启动用户资料请求和通知请求。如果两个都必须成功，就用 `try { await Promise.all([profile, notices]) } catch (error) { ... }`。若允许通知失败，我用 `allSettled` 决定各区域显示成功内容还是错误提示。发出的请求是否能被取消由请求 API 决定。

### 打分要点

- 能说明 async 的返回、异常和 await 的恢复行为，展示正确捕获方法。
- 能把请求的启动时机与等待时机区分开，按依赖选择并发或串行。
- 能解释两种聚合 API 的结果顺序、失败规则和取消边界。
