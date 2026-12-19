"""从自我介绍中筛出可以放进项目题题干的项目名。"""
from __future__ import annotations

import re

from ..evaluation.placeholder import QUOTED_NAME, extract_projects

PROJECT_SUFFIXES = ("系统", "平台", "网站", "小程序", "app", "应用", "商城", "助手", "工具", "管理端", "博客")
EXCLUDED_WORDS = ("大学", "学院", "学校", "专业", "实习", "岗位", "方向")
TECH_STACK_NAMES = ("java", "spring boot", "vue", "vue 3", "vue3", "react", "vite", "redis", "mysql",
                    "javascript", "typescript", "node.js", "python", "html", "css", "docker", "git")
FILLERS = ("非常多", "很多", "一个", "几个", "一些", "这个", "那个", "的一个", "的", "一款", "一套")
_CONJUNCTION_PROJECT = re.compile(
    r"(?:和|以及|还有|、)(?:一个|一款)?([\u4e00-\u9fffA-Za-z0-9]{2,14}?(?:系统|平台|小程序|网站|App|app|应用|商城|助手|工具|博客))"
)


def extract_project_hooks(intro_text: str, keywords: list[str]) -> list[str]:
    quoted = {name.strip() for name in QUOTED_NAME.findall(intro_text)}
    conj = [m.group(1).strip() for m in _CONJUNCTION_PROJECT.finditer(intro_text)]
    candidates = dict.fromkeys(name.strip() for name in [*extract_projects(intro_text), *conj, *keywords])
    hooks = []
    for name in candidates:
        if not 2 <= len(name) <= 16 or name not in intro_text:
            continue
        if any(word in name for word in EXCLUDED_WORDS) or name.startswith(FILLERS) or name.endswith(FILLERS):
            continue
        if name.casefold() in TECH_STACK_NAMES:
            continue
        if name in quoted or name.casefold().endswith(PROJECT_SUFFIXES):
            hooks.append(name)
    # 去掉被更长项目名完整包含的重复子串（如「Vue搜索列表平台」与「搜索列表平台」）
    deduped = [h for h in hooks if not any(h != other and h in other for other in hooks)]
    return sorted(deduped, key=intro_text.index)[:3]
