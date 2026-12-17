## Vue 响应式

### 核心讲解

- Vue 3 的 `reactive()` 返回 Proxy。在组件渲染等响应式副作用执行时，属性读取经过代理，记录当前副作用对该对象属性的依赖（track）。修改属性时通知相关依赖（trigger），由调度器安排组件更新。单个 `ref` 通过 `.value` 的 getter/setter 追踪。 [Vue 3 深入响应式系统](https://vuejs.org/guide/extras/reactivity-in-depth.html)
- Vue 2 初始化时用 `Object.defineProperty` 转换已有属性，直接新增属性或通过下标改数组元素有检测限制。对已有响应式对象可用 `Vue.set`，数组还可用 `splice`。Vue 3 通过代理能拦截属性新增和删除。 [Vue 2 响应式限制](https://v2.vuejs.org/v2/guide/reactivity.html)
- `ref` 可持有基本类型，也可持有对象并通过 `.value` 替换整个值。`reactive` 适合在同一对象上更新多个字段，依赖代理引用。脚本中读取 ref 通常要写 `.value`，模板有解包规则。 [Vue 响应式基础](https://vuejs.org/guide/essentials/reactivity-fundamentals.html)

### 常见误区

- 修改原对象会绕开 Proxy，应通过代理读写。把 `reactive` 的基本类型属性解构到普通变量后，局部变量也失去属性访问链路，可用 `toRefs` 保留连接。
- 状态修改会触发更新调度，面向 DOM 的读取如需等待本次更新可用 `nextTick()`。

### 优秀回答范例

组件渲染时读取 Vue 3 Proxy 上的 `state.count` 会依赖收集（track），写入后触发更新（trigger），调度器再安排重渲染。Vue 2 用 `Object.defineProperty` 包装已有属性，直接新增属性时需要 `Vue.set` 等办法。单个计数器或需要整体替换的值，我用 `ref` 和 `.value`。多个一起读写的对象字段可以放进 `reactive`。

### 打分要点

- 主问需说明 Proxy 的读写拦截、依赖收集、触发更新和调度之间的关系。
- 主问需说出 Vue 2 的实现及至少一种检测限制，并解释 Vue 3 的区别。
- 追问需比较 `ref` 的值访问和替换与 `reactive` 的对象代理，能举出选用场景。
