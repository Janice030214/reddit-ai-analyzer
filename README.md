# r/LocalLLaMA Reddit 热帖分析仪

这是一个基于 Python (FastAPI) 和纯 HTML/JS 构建的全栈应用程序。
它可以自动从 Reddit (r/LocalLLaMA) 抓取特定时间段内的热门帖子，并调用 PPIO 派欧云的 AI 大模型，为你自动生成**一句话总结**和**关键词标签**。支持 SSE 流式渲染，体验如丝般顺滑。

## 🚀 核心特性
- **免认证抓取**：自动捕获并绕过 Reddit 的 429 频控限制，无需申请繁琐的官方 OAuth API。
- **SSE 流式输出**：前端无需干等，处理完一条帖子立刻展示成精美的卡片。
- **大模型总结**：内置兼容 OpenAI API 的 PPIO 大模型调用（并针对免费额度设置了自动退避重试）。

---

## 💻 如何在其他电脑上运行本项目？

### 第一步：准备环境
确保你的电脑上安装了 **Python 3.9+**。
打开终端（Terminal），进入本项目目录，运行以下命令安装必需的依赖：

```bash
pip install -r requirements.txt
```

### 第二步：配置 API Key (PPIO)
为了让 AI 总结功能生效，你需要配置大模型的 API 密钥。

1. 在项目根目录下，复制 `ppio.env.example` 文件并重命名为 `ppio.env`。
2. 打开 `ppio.env`，填入你的真实信息：
   ```env
   PPIO_API_KEY=sk_这里填入你的真实API_KEY
   PPIO_MODEL=zai-org/glm-5-turbo
   PPIO_BASE_URL=https://api.ppinfra.com/v3/openai
   ```

*(注意：`.gitignore` 已经配置好会忽略 `ppio.env` 文件，防止你把私钥泄露到 GitHub 上。)*

### 第三步：启动服务
在终端中运行以下命令启动 FastAPI 后端服务器：

```bash
python app.py
# 或者使用：uvicorn app:app --host 127.0.0.1 --port 8008
```

启动成功后，在浏览器中打开 [http://127.0.0.1:8008](http://127.0.0.1:8008) 即可开始分析！

---

## 🛠️ 文件结构说明
- `app.py`: 后端 FastAPI 核心逻辑，包含爬虫、AI 请求、429 频控重试、日期解析。
- `templates/index.html`: 前端界面模板，采用 Tailwind CSS，负责 SSE 的接收和 DOM 渲染。
- `requirements.txt`: 运行该项目所需的全部 Python 库。
- `ppio.env.example`: 环境变量配置模板文件。