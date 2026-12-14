# 第三方组件许可证

`wheels/` 下的 wheel 是为了**离线构建**（`pip install --no-index`）而随仓库分发的第三方包。
它们不是本项目代码，各自遵循原作者的许可证。许可证全文见本目录下对应子目录。

| 包 | 版本 | 许可证 | 用途 | 许可证文件 |
|----|------|--------|------|-----------|
| [requests](https://pypi.org/project/requests/) | 2.34.2 | Apache-2.0 | HTTP 请求（天气 API、机器人 Webhook） | `requests-2.34.2/LICENSE`、`requests-2.34.2/NOTICE` |
| [lunardate](https://pypi.org/project/lunardate/) | 0.3.0 | **GPL-3.0-or-later** | 公历转农历（每日一句的农历日期） | `lunardate-0.3.0/LICENSE.txt` |
| [urllib3](https://pypi.org/project/urllib3/) | 2.8.0 | MIT | requests 的传输层 | `urllib3-2.8.0/LICENSE.txt` |
| [certifi](https://pypi.org/project/certifi/) | 2026.7.22 | MPL-2.0 | CA 根证书包 | `certifi-2026.7.22/LICENSE` |
| [charset_normalizer](https://pypi.org/project/charset-normalizer/) | 3.5.2 | MIT | requests 的字符集探测 | `charset_normalizer-3.5.2/LICENSE` |
| [idna](https://pypi.org/project/idna/) | 3.20 | BSD-3-Clause | requests 的域名编码 | `idna-3.20/LICENSE.md` |

## 关于 lunardate 的 GPL-3.0

`lunardate` 采用 **GPL-3.0-or-later**，是这份依赖里唯一带传染性的许可证。分发含该包的镜像或 wheel 时，
必须同时提供其许可证全文——本目录即为此用途。

如果要在**不可用 GPL 的场合**使用本项目，可以：

1. 卸掉 `lunardate` 依赖，把 `app/utils.py` 里农历日期的调用去掉（农历只用于「每日一句」的展示，不影响推送主流程）；
2. 或自行替换为许可证更宽松的农历实现。

改动后需重跑 `python3 tests/test_holiday.py` 确认节假日判定不受影响。

## 更新 wheel 时

新增或升级 wheel 后，同步抽取许可证：

```bash
cd daily-reminder-docker/wheels
for w in *.whl; do
  base="${w%%-*}-$(echo "$w" | cut -d- -f2)"
  mkdir -p "LICENSES/$base"
  unzip -o -j -q "$w" '*/licenses/LICENSE*' '*/licenses/NOTICE*' -d "LICENSES/$base"
done
```

并更新本文件的表格。
