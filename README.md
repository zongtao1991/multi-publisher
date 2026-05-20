# multi-publisher 📤

自媒体多平台一键发布工具。本地素材目录 + 一条命令 → 同时发到 B站 + 公众号。

## 支持平台

| 平台 | 视频 | 图文 | 认证方式 |
|------|:----:|:----:|---------|
| B站 | ✅ 投稿 | ✅ 专栏 | Cookie |
| 公众号 | ✅ 素材上传 | ✅ 草稿→发布 | AppID + Secret |

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置凭据

```bash
cp credentials.yaml.example credentials.yaml
# 编辑 credentials.yaml，填入 B站 Cookie / 公众号 AppID
```

**B站 Cookie 获取：**
1. 浏览器登录 bilibili.com
2. F12 → Application → Cookies
3. 复制 `SESSDATA`、`bili_jct`、`buvid3`、`DedeUserID`
4. 存为 JSON 文件或直接写入 credentials.yaml

**公众号配置：**
1. 登录 mp.weixin.qq.com
2. 开发 → 基本配置 → AppID / AppSecret
3. 添加 IP 白名单

### 3. 准备内容目录

```
my-content/
├── video.mp4        # 视频文件
├── cover.jpg        # 封面图
├── article.md       # 文章正文（图文类型用）
└── publish.yaml     # 发布配置
```

### 4. 编写 publish.yaml

```yaml
type: video
title: "我的视频标题"
tags: ["tag1", "tag2"]
cover: cover.jpg

bilibili:
  enabled: true
  video: video.mp4
  partition: "生活/日常"

wechat_mp:
  enabled: true
  video: video.mp4
```

详见 `sample/publish.yaml` 完整示例。

### 5. 一键发布

```bash
# 发布到所有启用平台
python main.py publish ./my-content/

# 仅发布到 B站
python main.py publish ./my-content/ -p bilibili

# 仅校验不发布
python main.py publish ./my-content/ --dry-run

# 详细日志
python main.py publish ./my-content/ -v
```

## CLI 命令

```
python main.py publish <目录> [-p 平台] [--dry-run] [-v]
python main.py status                 # 检查各平台登录状态
```

## 内容类型

### 视频类型 (`type: video`)

- B站：上传视频 → 投稿（需指定分区）
- 公众号：上传为视频素材

### 图文类型 (`type: article`)

- B站：发布为专栏文章（Markdown → HTML）
- 公众号：创建草稿 → 发布（Markdown → HTML，自动上传内嵌图片）

## B站分区参考

| 分区 | tid |
|------|-----|
| 生活/日常 | 21 |
| 生活/美食 | 76 |
| 科技/数码 | 95 |
| 知识/科学科普 | 201 |
| 知识/财经商业 | 207 |

完整列表见 `adapters/bilibili.py` 中的 `PARTITION_MAP`。

## 注意事项

- B站 Cookie 有有效期，过期后需重新获取
- 公众号需在 IP 白名单中添加运行机器的 IP
- 公众号订阅号与服务号 API 权限不同，部分接口仅服务号可用
- 发布间隔 2-5 秒随机延迟，降低风控风险
- 视频上传受文件大小和网络限制，大文件请耐心等待

## 项目结构

```
multi-publisher/
├── main.py              # CLI 入口
├── config.py            # 凭据加载
├── models.py            # 数据模型
├── loader.py            # publish.yaml 解析
├── adapters/
│   ├── base.py          # 适配器基类
│   ├── bilibili.py      # B站适配器
│   └── wechat_mp.py     # 公众号适配器
├── credentials.yaml     # 凭据配置（不提交 git）
├── credentials/         # Cookie/Token 缓存
├── sample/              # 示例配置
└── requirements.txt
```
