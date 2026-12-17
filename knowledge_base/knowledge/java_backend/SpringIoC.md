## Spring IoC

### 核心讲解

Spring 容器从配置类、组件扫描等 Bean 定义创建和组装对象。`OrderService` 的构造器接收 `OrderRepository`，应用或测试可以传入符合接口的实现。两个对象如果都在构造时要求对方先存在，会形成不可解析的构造器循环，通常可抽出共同依赖或调整职责。 [Spring 依赖注入](https://docs.spring.io/spring-framework/reference/core/beans/dependencies/factory-collaborators.html)

同一接口出现两个候选时，用 `@Qualifier` 缩小候选范围，或用 `@Primary` 为单值注入提供默认选择。按请求路由时，可注入 `Map<String, PaymentGateway>`，由业务代码根据受控的渠道键选择。Bean 的默认 `singleton` 作用域为同一容器、同一 Bean 定义共享实例，`prototype` 每次向容器索取时创建新实例。 [Spring 候选选择](https://docs.spring.io/spring-framework/reference/core/beans/annotation-config/autowired-qualifiers.html) · [Spring Bean 作用域](https://docs.spring.io/spring-framework/reference/core/beans/factory-scopes.html)

### 常见误区

把线程私有或请求私有的数据存进 singleton 实例字段会造成并发共享。prototype 直接注入 singleton 时只在后者创建时解析一次。若每次调用都需要新实例，可注入 `ObjectProvider<T>` 后按需取用。

### 优秀回答范例

我把 `OrderRepository` 声明为构造器参数，由容器组装。单测可以直接用内存实现创建服务。有多个同类型实现时，用 `@Qualifier` 表明该服务的选择。若同一服务根据订单渠道使用不同实现，就注入一个实现映射并按业务键查找。

### 打分要点

- 能说明组装依赖的责任、构造器注入的可测试性和循环依赖的拆解办法。
- 能区分 `@Qualifier`、`@Primary` 和注入多个候选的用法。
- 能解释 singleton 注入 prototype 的解析时机，以及按需获取的方案。
