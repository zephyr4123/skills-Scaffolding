-- 等右边的 agy 第一次说完，打印一行结果就退出。靠 Rex 推送的事件，不轮询。
-- 用法：rex do watch.lua block=<完整 block_id> --for 60m
-- 输出：done 说完了 / error 出错了 / closed pane 被关了。超时由 --for 负责。
local target = rex.args.block
local started = false

local function finish(result)
  print(result)
  rex.stop(0)
end

local function check(record)
  if record.state == "working" then
    started = true
  elseif record.state == "error" then
    finish("error")
  elseif record.state == "done" or (record.state == "idle" and started) then
    -- 人正看着那个 pane 时，说完后会直接变成 idle；刚启动还没开工时也是 idle，所以要看 started
    finish("done")
  end
end

rex.on("terminal.program_status_changed", function(ctx, ev)
  -- 带 id 的是 agy 内部子任务的状态，不算整体说完
  if ctx.block_id == target and (ev.id == nil or ev.id == "") then check(ev.record) end
end)

rex.on("block_closed", function(ctx, ev)
  if ev.block_id == target then finish("closed") end
end)

-- 监听挂上之前可能已经有状态了，补看一次
-- 用 rex.block.call：文档里的 rex.block(...) 写法 Rex 1.0.1 还不支持
local now = rex.block.call("com.superlogical.terminal", "program_status", { block_id = target })
if not now then finish("closed") end
for _, record in ipairs(now.records or {}) do
  if record.id == nil or record.id == "" then check(record) end
end
