import os
from playwright.sync_api import sync_playwright
out = os.path.dirname(os.path.abspath(__file__))
with sync_playwright() as p:
    b = p.chromium.launch(args=["--no-proxy-server"])
    pg = b.new_page(viewport={"width": 1100, "height": 800})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto("http://localhost:5173/")
    pg.get_by_text("Web 前端开发").click()
    pg.screenshot(path=f"{out}/ui_1_pick.png")
    pg.get_by_role("button", name="开始面试").click()
    pg.wait_for_selector(".msg.interviewer")
    replies = ["我是软件工程大二学生，做过一个「社团活动小程序」项目，用 Vue 3 写前端。", "不会"]
    n = 0
    for i in range(40):
        if pg.locator("footer.done").count(): break
        pg.locator("textarea").fill(replies[min(i, 1)])
        pg.get_by_role("button", name="发送").click()
        pg.wait_for_function("() => !document.querySelector('.typing')", timeout=60000)
        n += 1
        if i == 2: pg.screenshot(path=f"{out}/ui_2_talk.png")
    pg.wait_for_selector("footer.done .el-table", timeout=10000)
    pg.screenshot(path=f"{out}/ui_3_done.png", full_page=True)
    print("rounds", n, "messages", pg.locator(".msg").count(), "errors", errors)
    b.close()
