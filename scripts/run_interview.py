import httpx, json, sys, time
c = httpx.Client(base_url="http://127.0.0.1:8765", trust_env=False, timeout=120)
pos = sys.argv[1]
answers = {
 "java_backend": ["我是浙江工商大学软件工程大二的学生，做过一个「校园二手交易平台」项目，后端用 Spring Boot 和 MySQL，我负责订单模块，想找 Java 后端实习。",
   "底层是数组加链表，链表太长会转成红黑树。put 的时候先算 hash 找到桶的位置。"],
 "web_frontend": ["我是软件工程大二学生，做过一个「社团活动小程序」项目，用 Vue 3 写前端，我负责活动列表和报名页面，想找前端实习。",
   "JS 是单线程的，同步代码先执行，然后 Promise.then 这种微任务先于 setTimeout 宏任务执行。"],
}[pos]
generic = "这个我了解一些，大概就是根据场景选合适的方案，我觉得主要看性能和可维护性吧。"
t = time.time(); r = c.post("/api/interviews", json={"position": pos}).json(); lat=[time.time()-t]
sid = r["session_id"]; m = r["message"]
log = [("面试官", m["stage"], m["action"], m["tier"], m["text"])]
i = 0
while not m["finished"]:
    a = answers[i] if i < len(answers) else generic
    if m["action"] == "reverse_qa": a = "请问团队平时用什么技术栈？实习生一般会做什么？"
    log.append(("学生", "", "", "", a)); i += 1
    t = time.time(); m = c.post(f"/api/interviews/{sid}/answer", json={"text": a}).json()["message"]; lat.append(time.time()-t)
    log.append(("面试官", m["stage"], m["action"], m["tier"], m["text"]))
snap = c.get(f"/api/interviews/{sid}").json()
out = {"position": pos, "turns": log, "latency_sec": [round(x,2) for x in lat], "decisions": snap["decisions"], "questions": snap["questions"]}
json.dump(out, open(f"interview_{pos}.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
for row in log: print(row[0], row[1], row[2], "|", row[4])
print("latency", out["latency_sec"])
