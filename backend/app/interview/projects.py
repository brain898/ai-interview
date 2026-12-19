"""从自我介绍中筛出可以放进项目题题干的项目名。"""
from __future__ import annotations

from ..evaluation.placeholder import QUOTED_NAME, extract_projects

PROJECT_SUFFIXES = ("系统", "平台", "网站", "小程序", "app", "应用", "商城", "助手", "工具", "管理端", "博客")
EXCLUDED_WORDS = ("大学", "学院", "学校", "专业", "实习", "岗位", "方向")
TECH_STACK_NAMES = ("java", "spring boot", "vue", "vue 3", "vue3", "react", "vite", "redis", "mysql",
                    "javascript", "typescript", "node.js", "python", "html", "css", "docker", "git")
FILLERS = ("非常多", "很多", "一个", "几个", "一些", "这个", "那个", "的一个", "的", "一款", "一套")


def extract_project_hooks(intro_text: str, keywords: list[str]) -> list[str]:
    quoted = {name.strip() for name in QUOTED_NAME.findall(intro_text)}
    candidates = dict.fromkeys(name.strip() for name in [*extract_projects(intro_text), *keywords])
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
    return sorted(hooks, key=intro_text.index)[:3]
