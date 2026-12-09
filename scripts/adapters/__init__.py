"""各引擎的机器层适配器：一个引擎一个模块（claude_code、codex、antigravity），引擎模块之间互不引用（测试校验）。

每个引擎模块提供统一接口，由 install.py 编排：
  LABEL                          引擎显示名
  install(m, apply) -> results   安装 / 补缺；apply=False 时只体检、不写入
  uninstall(m) -> results        撤掉本脚手架装进该引擎的组件

plugin_cli 不是引擎模块，是 Claude Code 与 Codex 共用的第三方插件安装流程（两者的插件命令同构）。
skill 链接不属于任何单个引擎（一个 skill 根可能由多个引擎共同读取），由 install.py 按根统一处理。
"""
