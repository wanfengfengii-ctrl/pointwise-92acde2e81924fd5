# 科技馆双屏展映服务

展陈组交付横幅修订，内容员核对左右页，值班员按展次拍表切幕，交班员核对两屏实际亮出的页。Python 3.11 标准库即可运行。各屏使用独立 SQLite 文件，值班台与交班台各自保存回执和实显收件。

```sh
python3 -B check_project.py
python3 -B -m tests.workflow
python3 -B -m show.runtime --data ./exhibit-data
```

回归入口由工程运行环境提供。演示使用 `samples/day.json` 和临时目录，依次校样、开场、备页、确认、发拍和复盘。服务默认监听本机的 8050（值班台和交班）、8051（左屏）、8052（右屏），启动时打印实际端口。`--role desk`、`--role left`、`--role right` 可分别启动三端，使用同一个 `--data` 目录和一致的端口设置。屏端离线消费既定拍时只需要自己的数据库。接口供同一展映站内的可信调用方使用。

## 值班台

JSON 请求使用下列字段，GET 参数放在查询串。展次、修订、校样和请求号由字母、数字、下划线或连字符组成。修订最多 64 字符，其他标识最多 96 字符。拍号为正的 64 位有符号整数，拍表严格递增且可跨号。

| 方法与路径 | 入参 | 结果 |
| --- | --- | --- |
| `POST /proofs` | `revision`, `rows`, `seam` | 冻结结果 `proof`, `revision`, `pages` |
| `GET /proofs` | `proof` | 原冻结结果 |
| `POST /sessions` | `session`, `opening`, `scenes`, `beats` | 原开场回执，两屏初态已装好 |
| `GET /sessions` | `session` | 现行拍表和可播校样 |
| `POST /arrangements` | `session`, `scenes`, `beats` | 在现有拍表尾部追加拍并加入可播校样 |
| `POST /preparations` | 屏端 `/stage` 返回的 `preparation` 对象 | 接收备页回报，可重投，可延迟送达 |
| `POST /selections` | `request`, `session`, `beat`, `proof` | 原号回执，状态为 `pending`、`confirmed` 或 `not_aired` |
| `GET /selections` | `request` | 读取当前回执，同参 POST 可续办待定请求 |
| `POST /pulses` | `session`, `beat`，可选 `deliver` 布尔值，默认 `true` | 原公共拍与各屏投递结果，`false` 时只发布信号 |
| `GET /pulses` | `session`, `beat` | 已发布的原公共拍 |

`rows` 是非空等宽整数矩形，`seam` 是从零起算的内部列界。左右页分别取 `[0,seam)`、`[seam,width)`，保留原行序和整数像素。同一修订、矩形及分缝重投复领原校样。不同修订即使像素一致也拥有自己的校样和页身份。页由 `origin` 和 `pixels` 组成，出处对象为 `{"proof":"p-B","revision":"B","side":"left","start":0,"stop":2}`。`scenes` 是校样号数组，首幕自动可播。同参重投开场补齐未安装的屏端初态，并返回原回执。随后追加的拍表与屏端已建立的亮页继续有效。

备页回报的 `generation` 标识某侧某展次的一次当地准备。即使回报尚在传送，候选换入也会使旧准备失效。两屏保全的具体准备必须属于同一选播请求才会确认。已保全的候选持续占用该屏候选位，直到对应公共拍被本屏消费。拍号必须按已登记顺序首次发布。`pulse.decision` 为 `null` 时续显，为整幕决定时包含原请求及左右屏对应的资格。已发布信号可以交给离线屏端补投。

## 左右屏端

| 方法与路径 | 入参 | 结果 |
| --- | --- | --- |
| `POST /stage` | `session`, `beat`, `side`, `origin` | 当地备页及 `preparation` |
| `POST /public-pulse` | 值班台返回的 `pulse` 对象 | 当地实显 `actual` 和可送交复盘的 `report` |
| `GET /local-actual` | `session`, `beat` | 该屏档存的原实显与回报 |

各屏按公共拍的 `previous` 字段核对当地消费边界。晚到旧拍复领当时的实显，当前亮页仍按最新已消费拍保留。屏端也通过站内控制接口 `/opening-install` 与 `/claim` 接收值班台的首幕安装和保全申请。备页需要可用的校样和计划资料，消费既定拍无须向任何另一端取数。

## 交班复盘

`POST /actuals` 接收屏端 `report` 对象，字段为 `session`、`beat`、`side`、`origin`。返回 `accepted` 或 `duplicate` 接纳状态及 `review`。`GET /reviews?session=S&beat=12` 返回 `pending` 或 `reconciled`、收到的实显、未到的屏位及已核校样。两侧来源不相配时，两份事实均保留，且理由为 `incompatible`。选播回执可另按原号查询。

错误体为 `{"error":{"code":"...","message":"..."}}`。无效输入为 400，未知展次、拍或记录为 404，同号异参、候选被保全、跳拍、同侧矛盾回报等业务冲突为 409。开场安装失联时，503 后可以同参重投补办。发拍已保存但单屏投递失败时，该屏列为 `pending` 并附原因，原拍仍可重送。
