# 双屏遮幕切场

## 值班台

`POST /pulses` 在原有字段上接受 `guarded: true`，此时须传 `deliver: false`。请求针对下一尚未发出的公共拍。该拍已有确认切幕，拍表中的直接前一拍已由 `/reviews` 核齐。前拍尚待核时返回 202。每展次只可签一个保护拍。成功响应仍有 `pulse` 和 `delivery`，`pulse` 带 `guarded: true`，`delivery` 为空对象。`GET /pulses` 及保护发拍同参复投返回同一原信号。已发普通拍与保护拍之间的模式改报返回 409。

保护拍未签结时，首次发布后拍返回 202。已经发布的拍照常复领。原选播确认和保护信号始终按原值复领，切场终局的实显以屏端实际恢复结果为准。

## 屏端

向对应屏端发送 `POST /guarded-cut`，JSON 包含 `pulse`、`request`、`action`，可用 `evidence` 数组原样携带先前领到的原执。`pulse` 是值班台签出的完整保护信号，`request` 是本端操作号，沿用 README 中请求号的格式。`cover` 为左屏遮幕，`switch` 为申请切换，`abort` 为申请中止，`restore` 为恢复到相应终局。服务统一公布中止截止点、各动作送达的屏端及需要随附的原执。服务可公布领取相关原执所需的办理动作。沿用站内可信调用约定，调用方原样转送服务签发的信号和原执。

`action: "inspect"` 在任一屏查询，不改变状态，响应 `visible` 为本屏当前可见校样号，遮幕时为 `null`。成功的办理响应含 `visible` 和 `receipt`，并随附 `bulletin`：统一公布中止截止点 `abort_deadline`（左屏遮幕时公布，跨屏原执携带后右屏同样可查）、各动作可送达的屏端 `routes` 及随附原执要求、领取原执的办理动作。操作重开后同号同参可续办或复领同一 `receipt`，查询当前可见页用 `inspect`。与本次保护信号不符的原执、已成功号改参或与既定终局冲突返回 409，尚缺继续办理的依据返回 202（响应体仍带 `visible` 与 `bulletin`）。202 适用于前拍未核齐、保护拍未签结时发后拍、缺少跨屏原执以及少一端终态原执等情形。普通 `/public-pulse` 收到保护信号返回 409（`guarded_signal_blocked`）。

中止终局为 `aborted`，两屏恢复显示前拍校样。切换终局为 `switched`，两屏实际显示确认的新校样。各屏完成该拍时签发本端终态原执。`GET /local-actual` 仍按本端已完成的拍返回实际页和原格式回报。遮幕本身没有实显回报。

## 签结

`POST /guarded-close` 接收 `session`、`beat` 和 `receipts`，其中 `receipts` 按 `left`、`right` 递交两端原样签发的终态原执。少一端返回 202，串拍或矛盾原执返回 409（屏位不符 `receipt_wrong_screen`、拍不符 `receipt_wrong_beat`、终局不一致 `terminal_conflict`、原执令牌失效 `receipt_tampered`）。成功响应含 `session`、`beat`、`outcome` 和按 `left`、`right` 列出的 `reports`，首次为 `accepted`，同参重投为 `duplicate` 且复领同一结果。签结同时把该保护拍标记为已签结，后拍方可发布。将两份回报分别交 `/actuals`，便可经 `/reviews` 按原格式领到该拍实际核对结果。

## 原执

每份原执含 `session`、`beat`、`side`、`action`、原 `pulse` 与 `token`；终态原执另带 `outcome`（`switched` 或 `aborted`），遮幕原执与终态原执携带公布的 `abort_deadline`。`token` 是原执正文（不含 token 自身）的 SHA-256 摘要，任何一端都可离线复核，改动任一字段即失效。跨屏办理只接收与本次 `pulse` 同展次同拍的原执，异拍原执返回 409。

## 三拍样例

沿用 `samples/day.json` 中的 A、B 校样。展次 S 使用拍表 `[11, 12, 14]`。A 开场，两份第11拍实显回报交齐后核为 `p-A`。两屏各备 B，值班台确认第12拍选播 B。保护发拍请求为 `{"session":"S","beat":12,"deliver":false,"guarded":true}`。

先让右屏尝试切换，左屏尚未遮幕时右屏待核，仍为 A/A。左屏遮幕可查到 `null/A`。这时停值班台，屏端仍可交接。切换办成时依次见到 `null/B` 和 B/B，值班台重开核齐终态后发第14拍续显 B。另一次演练在截止点前成功中止，再送出原先扣留的切换请求，两屏最终都是 A。切换先越过截止点的演练里，中止返回 409，最终为 B/B。

`guarded_fixture.py` 的 `prepare_cut` 用原 HTTP 接口办到第12拍的选播确认。它的 `hold_post` 可代为送出一个请求，回包由代送方保留，调用方可重开服务、复投原请求后再对比手上的回包。`observe --probe-v1` 观察冻结版先送右屏时的实显及后拍资格。

## 运行

服务使用 README 声明的 Python 3.11 和各端原 SQLite 库。运行清单 `.pointwise-runtime.json` 的 `start` 启动值班台与两个屏端，`/health` 返回就绪状态和左右屏端口。`setup`、`verify`、`demo` 分别记录准备、验证和演示命令，命令均以 argv 数组表示。原启动入口仍可用于单独启动各端。
