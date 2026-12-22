"""启动前后端后运行。可用 INTERVIEW_URL 指定地址，VOICE_WAV 指定合成语音文件。"""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL = os.environ.get("INTERVIEW_URL", "http://localhost:5173").rstrip("/")
AUDIO = os.environ.get("VOICE_WAV")


def run(browser, position, width):
    page = browser.new_page(viewport={"width": width, "height": 820})
    page.set_default_timeout(20000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL)
    page.get_by_text(position, exact=True).click()

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    button("粘贴文本").click()
    resume = page.get_by_role("dialog", name="准备简历")
    expect(resume.get_by_placeholder("粘贴简历正文")).to_be_visible()
    resume.get_by_role("tab", name="编辑事实").click()
    expect(button("确认使用")).to_be_visible()
    button("取消").click()
    expect(resume).to_be_hidden()
    button("开始面试").click()
    box = page.locator("textarea")
    expect(box).to_be_visible(timeout=65000)
    record_url = URL + "/api/interviews/" + page.url.split("/")[-1]
    # 侧栏直达和选岗页续面必须进入同一场，不能重复创建。
    original_url = page.url
    page.get_by_role("menuitem", name="题库浏览").click()
    expect(page).to_have_url(URL + "/questions")
    page.get_by_role("menuitem", name="模拟面试").click()
    expect(page).to_have_url(original_url)
    expect(box).to_be_visible()
    page.goto(URL)
    expect(page.get_by_role("button", name="继续")).to_have_count(1)
    button("继续面试").click()
    expect(page).to_have_url(original_url)
    expect(box).to_be_visible()
    page.set_viewport_size({"width": 690, "height": 398})
    box.fill("我负责项目中的语音输入。\n" * 12)
    assert page.locator(".interview .list").evaluate("el => el.clientHeight >= 64")
    expect(button("发送")).to_be_in_viewport()
    box.fill("")
    page.set_viewport_size({"width": width, "height": 820})
    avatar = page.locator(".avatar video").first
    poster = avatar.get_attribute("poster") if avatar.count() else None
    box.fill("我做过一个「校园管理系统」项目。")
    if AUDIO:
        button("录音").click()
        button("取消").click()
        expect(box).to_have_value("我做过一个「校园管理系统」项目。")
        button("录音").click()
        expect(button("完成录音")).to_be_visible()
        box.press("Control+Enter")
        expect(page.locator(".msg.student")).to_have_count(0)
        page.wait_for_timeout(6200)
        # 首次上传遇到限流，随后应直接重发同一段录音，保留手写草稿。
        page.route("**/api/asr", lambda route: route.fulfill(status=429, json={}), times=1)
        button("完成录音").click()
        expect(button("重试识别")).to_be_visible()
        expect(box).to_have_value("我做过一个「校园管理系统」项目。")
        with page.expect_response("**/api/asr", timeout=95000) as response:
            button("重试识别").click()
        result = response.value.json()
        assert response.value.ok, result
        expect(box).to_have_value("我做过一个「校园管理系统」项目。\n" + result["text"])
        button("回听最近一段录音").click()
        button("停止回听").click()
        print(position, result["provider"], result["duration_sec"], result["latency_ms"], result["text"])
        box.fill(box.input_value() + "我负责接口设计。")

    # 后端已处理成功，但前端只收到网关错误。重试必须恢复到下一题。
    def lose_response(route):
        assert route.fetch().ok
        route.fulfill(status=502, json={"detail": "回复丢失"})

    page.route("**/answer", lose_response, times=1)
    text = box.input_value()
    button("发送").click()
    expect(button("重试")).to_be_visible(timeout=65000)
    expect(box).to_have_value(text)
    button("重试").click()
    expect(page.locator(".msg.interviewer:not(.typing)")).to_have_count(2)
    expect(box).to_have_value("")
    turns = page.request.get(record_url).json()["turns"]
    assert len(turns) == 3 and turns[1]["text"] == text
    if AUDIO:
        assert turns[1]["asr"] == {"provider": result["provider"], "raw_text": result["text"], "edited": True}
        assert turns[1]["expression_stats"]["duration_sec"] == result["duration_sec"]
        assert turns[1]["expression_stats"]["char_count"] == len(result["text"])
    page.reload()
    expect(page.locator(".msg.student")).to_have_text(text)
    if poster:
        assert avatar.get_attribute("poster") == poster
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for i in range(30):
        if button("生成报告").is_visible():
            break
        box.fill("不知道")
        with page.expect_response("**/answer", timeout=65000) as response:
            button("发送").click()
        assert response.value.ok
        if response.value.json()["message"]["finished"]:
            break
        expect(box).to_be_enabled()
    expect(button("生成报告")).to_be_visible()
    record = page.request.get(record_url).json()
    assert record["finished"]
    stages = [q["stage"] for q in record["questions"]]
    assert stages == ["project", "scene", "behavior"] + ["tech"] * 4, stages
    assert all(t["input_type"] == "text" for t in record["turns"][3::2])
    if poster:
        expect(page.locator(".tag")).to_have_text("已结束")
        page.reload()
        expect(page.locator(".tag")).to_have_text("已结束")
    button("生成报告").click()
    page.wait_for_url("**/report/*")
    expect(page.locator(".summary .total")).to_be_visible(timeout=65000)
    page.locator(".questions .question-title").first.click()
    button("重新作答").first.click()
    expect(page.get_by_role("dialog", name="重新作答").locator("textarea")).to_be_visible()
    page.keyboard.press("Escape")
    page.goto(URL)
    expect(button("开始面试")).to_be_visible()
    expect(button("继续面试")).to_have_count(0)
    assert not errors, errors
    print(position, width, "通过，回答轮数", len(record["turns"]) // 2)
    page.close()


if __name__ == "__main__":
    args = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]
    if AUDIO:
        args.append("--use-file-for-fake-audio-capture=" + str(Path(AUDIO).resolve(strict=True)))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=args)
        run(browser, "Java 后端开发", 1280)
        run(browser, "Web 前端开发", 390)
        browser.close()
