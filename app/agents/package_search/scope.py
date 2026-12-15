"""配置管理员每轮只判断本次请求，历史、OCR 和项目 Skill 不能扩大职责。"""

import re

# 故障可以是查包条件，例如“哪个版本修复了进程中断”。保留这些请求给模型判断。
_PACKAGE_CONTEXT = re.compile(
    r"重构包|软件包|升级包|安装包|补丁|整包|打包|查包|找包|发包|哪个包|哪些包|什么包|推荐包|包名|包里|包版本|版本|依赖|配置(?!管理员)|发布|构建|变更记录"
    r"|\b(?:packages?|patch(?:es)?|releases?|versions?|builds?|configuration|dependencies)\b",
    re.I,
)
_DIAGNOSTICS = re.compile(
    r"(?:分析|解读|排查|查看|解析|根据|从|看下|看看).{0,12}(?:日志|打印|报错|堆栈|logs?\b)"
    r"|(?:日志|打印|报错|堆栈|进程|小区|输出|截图).{0,40}"
    r"(?:分析|排查|原因|定位|正常|异常|中断|停止|崩溃|报错|故障|含义|说明什么|怎么看)"
    r"|(?:为什么|为何|怎么|如何|确认|判断|排查|定位).{0,30}(?:中断|崩溃|宕机|异常|报错|故障|是否正常)"
    r"|\b(?:analy[sz]e|interpret|inspect|check|read)\b.{0,30}\b(?:logs?|stack trace|output)\b"
    r"|\b(?:logs?|process|cell|output)\b.{0,40}\b(?:normal|healthy|stopped|crash(?:ed|ing)?|fail(?:ed|ing)?)\b",
    re.I | re.S,
)


def is_diagnostic_request(question: str) -> bool:
    return not _PACKAGE_CONTEXT.search(question) and bool(_DIAGNOSTICS.search(question))


def refusal(locale: str) -> str:
    if locale == "en":
        return (
            "Configuration Manager handles project configuration, package builds and package queries. "
            "For project behavior or source code, switch to Project Expert. "
            "For log interpretation or troubleshooting, switch to Log Analysis and attach the relevant logs."
        )
    return (
        "配置管理员只负责项目配置、软件打包和包信息查询，无法回答这个问题。"
        "了解项目原理或代码逻辑，请切换到「项目专家」。"
        "解读打印、判断运行状态或排查故障，请切换到「日志分析」并附上相关日志。"
    )
