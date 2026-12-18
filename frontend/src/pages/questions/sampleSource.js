// UI-01 页面样例数据源。
// 从 knowledge_base/question_bank/ 的 DATA-02.2 正式版本（收尾复算 5c9a92fb2976）抽样：
// 两个岗位各 1 道技术题、1 道项目题、1 道场景题，另有 2 道 common 共用行为题。
// 本文件只用于样例交互验证，不代表真实接口；UI-02 接入时由前端 API 模块替换。
export const sampleSource = {
  kind: 'sample',
  label: '页面样例',
  version: 'DATA-02.2 · 5c9a92fb2976',
  positions: [
    { id: 'java_backend', name: 'Java 后端开发' },
    { id: 'web_frontend', name: 'Web 前端开发' },
  ],
  questions: [
    {
      id: 'java-tech-001',
      position: 'java_backend',
      type: 'tech',
      topic: '集合框架',
      difficulty: 2,
      core: true,
      question: 'HashMap 的底层结构是什么？put 一个元素时发生了什么？',
      key_points: [
        '桶数组 链表 红黑树',
        '哈希扰动 桶下标',
        'equals 同键覆盖',
        '树化 阈值 8 容量 64',
        '扩容 负载因子 0.75',
      ],
      follow_ups: [
        {
          trigger: ['红黑树'],
          question: '使用红黑树组织冲突桶时，与 AVL 树相比有哪些取舍？',
        },
        {
          trigger: ['线程安全', '并发', '多线程'],
          question: '多线程下 HashMap 会出什么问题？一般怎么解决？',
        },
      ],
      source:
        '仓库原题，技术资料见 knowledge_base/knowledge/java_backend/集合框架.md（OpenJDK 21 源码及 Java API）。',
    },
    {
      id: 'java-project-001',
      position: 'java_backend',
      type: 'project',
      topic: '项目深挖',
      difficulty: 2,
      core: false,
      question: '{project}里你具体负责哪一块？用了哪些技术，为什么选它们？',
      key_points: [],
      follow_ups: [
        {
          trigger: ['Redis', '缓存'],
          question: '缓存和数据库的数据怎么保证一致？',
        },
      ],
      source: '仓库原有项目模板，已核对题干和项目名替换约定。待杨礼逐题审核。',
    },
    {
      id: 'java-scene-001',
      position: 'java_backend',
      type: 'scene',
      topic: '系统设计',
      difficulty: 2,
      core: false,
      question:
        '如果让你设计一个秒杀接口，一万人同时抢一百件商品，你会怎么防止超卖？',
      key_points: [
        '库存条件扣减 库存大于零 影响一行',
        '数据库事务 订单一起提交',
        '幂等键 唯一约束',
        '入口限流 消息队列削峰',
      ],
      follow_ups: [
        {
          trigger: ['消息队列', 'MQ'],
          question: '消息丢了怎么办？',
        },
      ],
      source:
        '仓库原题，技术资料见 knowledge_base/knowledge/java_backend/系统设计.md（MySQL、Redis 和 RabbitMQ 文档）。',
    },
    {
      id: 'fe-tech-001',
      position: 'web_frontend',
      type: 'tech',
      topic: 'JavaScript 事件循环',
      difficulty: 2,
      core: true,
      question: '讲一下浏览器里的事件循环，宏任务和微任务的执行顺序是怎样的？',
      key_points: [
        '调用栈 同步代码',
        '微任务 Promise.then',
        '后续任务 setTimeout',
        '微任务检查点 清空微任务队列',
      ],
      follow_ups: [
        {
          trigger: ['async', 'await'],
          question: 'await 后面的代码属于宏任务还是微任务？',
        },
      ],
      source:
        '仓库原题，技术资料见 knowledge_base/knowledge/web_frontend/JavaScript事件循环.md（HTML 标准及 MDN）。',
    },
    {
      id: 'fe-project-001',
      position: 'web_frontend',
      type: 'project',
      topic: '项目深挖',
      difficulty: 2,
      core: false,
      question: '{project}里你负责哪些页面或组件？状态管理是怎么做的？',
      key_points: [],
      follow_ups: [
        {
          trigger: ['性能', '卡顿', '首屏'],
          question: '你做过哪些性能优化？效果怎么衡量的？',
        },
      ],
      source: '仓库原有项目模板，已核对题干和项目名替换约定。待杨礼逐题审核。',
    },
    {
      id: 'fe-scene-001',
      position: 'web_frontend',
      type: 'scene',
      topic: '性能优化',
      difficulty: 2,
      core: false,
      question: '一个列表页要展示一万条数据，滚动明显卡顿，你会怎么优化？',
      key_points: [
        '录制滚动 性能定位 帧耗时',
        '虚拟列表 可视区域 缓冲区',
        '分页 按需加载',
        '节流 批量读取 集中写入 减少强制布局',
      ],
      follow_ups: [
        {
          trigger: ['虚拟列表', '虚拟滚动'],
          question: '虚拟列表里每一项高度不固定怎么办？',
        },
      ],
      source:
        '仓库原题，技术资料见 knowledge_base/knowledge/web_frontend/性能优化.md（Vue、TanStack Virtual 和 web.dev）。',
    },
    {
      id: 'common-behavior-001',
      position: 'common',
      type: 'behavior',
      topic: '团队协作',
      difficulty: 1,
      core: false,
      question: '讲一次你和队友意见不一致的经历，最后是怎么处理的？',
      key_points: ['具体情境', '自己的行动', '结果', '反思'],
      follow_ups: [],
      source: '仓库原有共用行为题，已核对题干与行为观察点。待杨礼逐题审核。',
    },
    {
      id: 'common-behavior-002',
      position: 'common',
      type: 'behavior',
      topic: '抗压',
      difficulty: 2,
      core: false,
      question: '说一件你在截止日期前差点做不完的事，你当时怎么安排的？',
      key_points: ['具体情境', '优先级取舍', '结果', '下次怎么改'],
      follow_ups: [],
      source: '仓库原有共用行为题，已核对题干与行为观察点。待杨礼逐题审核。',
    },
  ],
}
