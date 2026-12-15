## CSS

### 核心讲解

- 盒模型从内到外由内容区（content）、内边距（padding）、边框（border）和外边距（margin）组成。
- 声明 `width: 200px; padding: 0 20px; border: 2px solid` 时，`content-box` 的内容宽 200px，边框盒宽 244px。`border-box` 的边框盒宽 200px，内容宽 156px。两种算法都把 margin 留在边框盒之外。 [MDN box-sizing](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/box-sizing)
- 普通块布局中，同一块格式化上下文（BFC）内某些相邻的垂直外边距会合并，例如没有边框或内边距隔开的父元素和首个正常流子元素。给父元素设置 `display: flow-root` 可建立 BFC，阻止子元素的外边距与父元素合并。 [MDN 垂直外边距合并](https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Box_model/Margin_collapsing)

### 常见误区

- 两个普通块的相邻垂直正外边距如果发生合并，间距取较大的一个。例如 12px 和 20px 合并为 20px。
- `box-sizing` 决定声明尺寸算到哪一层。父元素的 `flow-root` 隔开父子外边距，同一 BFC 内满足条件的兄弟元素仍可能合并。

### 优秀回答范例

盒模型包含 content、padding、border、margin。设宽 200px、左右内边距各 20px、边框各 2px。`content-box` 按内容算，边框盒宽 244px。`border-box` 按边框盒算，边框盒宽 200px，内容宽 156px。两种算法下，外边距不计入声明宽度。如果子元素的上外边距和父元素合并，可以在父元素建立一个新的 BFC，例如用 `display: flow-root`。

### 打分要点

- 主问能按顺序说明盒模型的四层及其用途。
- 主问能区分两种 `box-sizing` 的尺寸边界，并说明两者都把外边距留在声明尺寸之外。可用 200px 和 244px 的例子验算。
- 追问能指出一种发生外边距合并的垂直布局，并解释 `flow-root` 隔开父子外边距的范围。
