## Spring AOP

### 核心讲解

Spring AOP 的连接点是方法执行，切点筛选要拦截的方法。`@Around` 包围目标调用，通常用 `proceed()` 执行目标并返回结果，再在 `finally` 记录耗时。需要区别正常返回和抛异常时，可分别用返回通知和异常通知。 [Spring 通知类型](https://docs.spring.io/spring-framework/reference/core/aop/ataspectj/advice.html)

Spring AOP 可用 JDK 接口代理或基于 CGLIB 的子类代理。外部经代理进入时才有拦截机会，目标内部的 `this.other()` 直接调用目标对象。可把相应操作拆到另一个 Bean 并通过注入调用。CGLIB 不能覆盖 final 方法，也不能为 final 类生成子类。 [Spring 代理机制](https://docs.spring.io/spring-framework/reference/core/aop/proxying.html)

### 常见误区

环绕通知遗漏 `proceed()` 会短路目标调用。只在正常返回后打印日志会漏掉异常路径。更换代理类型不能让目标对象内的自调用重新经过代理。

### 优秀回答范例

我用切点选服务方法，在环绕通知里用 `proceed()` 执行目标并原样返回结果，`finally` 记录时间。若注解方法是同一目标对象用 `this` 调到的，调用绕过代理，我会把它抽到独立 Bean，让调用者走 Bean 的代理。

### 打分要点

- 能解释切点、目标执行与通知的关系，以及环绕通知的返回值和异常处理。
- 能说明从代理调用和从 `this` 调用的区别，并给出跨 Bean 的调整。
- 能区分接口代理与子类代理，指出子类代理的 final 限制。
