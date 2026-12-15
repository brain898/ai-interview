## JavaScript 事件循环

### 核心讲解

- 在浏览器里，一段脚本作为任务执行，其中的同步代码先占用调用栈。定时器的等待时间到达后，其回调成为后续可执行的任务，口语常称宏任务。已兑现 Promise 的 `.then` 回调进入微任务队列。
- 在典型的脚本和定时器示例中，一个任务的同步代码返回、调用栈清空后，浏览器执行微任务检查点，把微任务队列排空，包括微任务执行时新加入的微任务。之后浏览器在合适时机可能更新渲染，并继续选取任务。 [HTML 事件循环](https://html.spec.whatwg.org/multipage/webappapis.html#event-loops) · [MDN 微任务详解](https://developer.mozilla.org/en-US/docs/Web/API/HTML_DOM_API/Microtask_guide/In_depth)
- `await` 先求值并让出当前 async 函数的执行。等待的 Promise 落定后，函数后续代码经 Promise 的微任务恢复，即使等待的值可立即取得也会异步继续。 [MDN async 函数](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Statements/async_function)

### 常见误区

- `setTimeout(fn, 0)` 的 0 表示延时请求，回调仍需等待当前任务和微任务的处理。
- 微任务不断添加微任务可能推迟渲染和其他任务。浏览器只在有渲染机会时更新画面。

### 优秀回答范例

一段脚本先执行调用栈上的同步代码。假设依次安排 `setTimeout(() => console.log("T"), 0)`、`Promise.resolve().then(() => console.log("P"))` 和 `console.log("S")`，输出是 `S P T`。同步输出 S 后做微任务检查点，清空微任务队列并输出 P，定时器回调 T 在后续任务中执行。执行到 `await` 时让出，等待完成后也通过微任务恢复。

### 打分要点

- 主问需分清同步代码、Promise 回调和定时器任务，正确解释示例的输出顺序。
- 主问需说清微任务检查点会处理新加入的微任务，以及渲染按机会执行。
- `await` 追问需区分 `await` 之前的同步执行与后续代码的微任务恢复。
