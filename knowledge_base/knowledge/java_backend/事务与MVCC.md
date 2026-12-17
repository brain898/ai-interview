## 事务与 MVCC

### 核心讲解

InnoDB 的普通一致性读按快照决定哪些版本可见，可通过 undo 链读取旧版本，也能看见事务自身的修改。在 READ COMMITTED（RC）下，每次一致性读取得新快照。在 REPEATABLE READ（RR）下，同一事务的普通一致性读通常复用首次一致性读取的快照，也可用 `START TRANSACTION WITH CONSISTENT SNAPSHOT` 在受支持的 RR 场景提前建立快照。 [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html)

`SELECT ... FOR UPDATE` 是锁定读，需要读并锁住当前记录，其他事务未提交时可能等待。库存校验可放入 `UPDATE ... WHERE stock > 0`，用影响行数决定成功与否。Spring 声明式事务通常在服务入口通过代理生效，默认对运行时异常和 `Error` 回滚，检查型异常可使用 `rollbackFor` 明确配置。 [InnoDB 隔离级别](https://dev.mysql.com/doc/refman/8.4/en/innodb-transaction-isolation-levels.html) · [Spring 声明式事务](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/annotations.html)

### 常见误区

RR 的重复读结论适用于同一快照里的普通一致性读，锁定读遵循其锁规则。长时间打开事务会让旧版本清理受阻。捕获异常且正常返回时，不能依靠默认异常规则触发回滚。

### 优秀回答范例

T1 在 RR 下普通读看见库存 5，随后 T2 把它改成 4 并提交。T1 再普通读通常仍见 5，如果改用锁定读并成功取得锁，就可能看见当前的 4。RC 下第二次普通读会重新取快照，也可看到已提交的 4。我会把防超卖条件放在更新语句里。

### 打分要点

- 能按 T1/T2 时序说明 RC 与 RR 的快照建立和复用，解释 undo 的用途。
- 能区分一致性读和锁定读，解释等待与同事务两次结果不同。
- 能说明声明式事务的代理边界及默认回滚规则。
