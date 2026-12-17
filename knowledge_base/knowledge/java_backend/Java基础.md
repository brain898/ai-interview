## Java 基础

### 核心讲解

- 基本类型的 `==` 比较值，数值比较会按语言规则做类型提升。引用类型的 `==` 判断两个引用是否指向同一对象，两个 `null` 也相等。 [JLS 相等运算符](https://docs.oracle.com/javase/specs/jls/se21/html/jls-15.html#jls-15.21)
- `equals` 的默认实现比较对象身份。类可重写它来定义逻辑相等。若两个对象 `equals` 为真，它们的 `hashCode` 必须相同。哈希容器先用散列值定位，再用 `equals` 确认同键。 [Object API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Object.html) · [OpenJDK HashMap](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/HashMap.java)
- `String.equals` 要求参数也是 `String`，并判断字符序列是否完全相同，区分大小写。字符串字面量会驻留，`intern()` 可取得同内容的池中规范引用。例如 `new String("hi")` 和字面量 `"hi"` 的 `equals` 为真，引用 `==` 为假。 [String API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/String.html)

### 常见误区

- 相同的 `hashCode` 可能来自哈希碰撞，仍需要比较 `equals`。
- 作为哈希键期间，修改参与 `equals` 和 `hashCode` 的字段可能让原条目按新值查不到。

### 优秀回答范例

用 `==` 比较基本类型时比较值，比较引用时看对象身份。默认的 `equals` 也看身份，`String` 重写后看字符内容。两个逻辑相等的对象必须有相同的 `hashCode`，这样 `HashMap` 才能定位到同一个候选桶，再用 `equals` 确认。不同对象允许出现哈希碰撞。

### 打分要点

- 主问需区分基本类型值比较、引用身份比较和可重写的逻辑相等。
- 主问需说出相等对象必须同哈希、同哈希还需确认相等，并解释哈希容器如何使用两者。
- 字符串追问需解释字符序列比较、字面量驻留与 `intern()`，并给出内容相等但引用不同的例子。
