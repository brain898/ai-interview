## Vue 组件通信

### 核心讲解

父组件通过 props 下发值，子组件通过声明并发出事件向直接父组件报告意图，由拥有状态的一方更新。自定义组件事件不会像 DOM 事件一样冒泡。兄弟组件可以把共享状态提升到最近的共同父组件。 [Vue props](https://vuejs.org/guide/components/props.html) · [Vue 组件事件](https://vuejs.org/guide/components/events.html)

默认组件 `v-model` 约定为 `modelValue` prop 和 `update:modelValue` 事件。带参数时，例如 `v-model:title`，对应 `title` prop 与 `update:title` 事件。深层树形结构可用 `provide/inject`，同键优先匹配最近的祖先。提供 `ref` 可保持响应连接，提供方可同时暴露更新方法，并把值包装为只读以约束写入。模块对外提供共享键时可用 `Symbol` 避免冲突。 [Vue 组件 v-model](https://vuejs.org/guide/components/v-model.html) · [Vue provide/inject](https://vuejs.org/guide/components/provide-inject.html)

### 常见误区

对象类型 prop 的嵌套字段在 JavaScript 中可能可写，这仍会让状态来源难追踪。应由拥有者更新。组件树注入只覆盖相应后代；需要跨页面共享时，考虑模块化共享状态或状态库。

### 优秀回答范例

筛选条用 props 接收选项，用事件让列表页更新共享的筛选条件。输入组件可用 `v-model` 的约定。深层表单让根表单 `provide` 一份只读 `ref` 和更新动作，后代用同一个 `Symbol` 键注入，业务写入仍集中在根表单。

### 打分要点

- 能说明 props、事件和共享状态的所有权，能选择状态提升的层级。
- 能说出默认组件 `v-model` 的 prop 和事件，并说明更新由谁执行。
- 能解释注入查找、响应式值、键冲突和写入边界。
