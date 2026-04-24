import asyncio
import json
import os
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from dotenv import load_dotenv

# 加载自定义的 ppio.env 文件
load_dotenv("ppio.env")

app = FastAPI()

# Make sure templates directory exists
os.makedirs("templates", exist_ok=True)
templates = Jinja2Templates(directory="templates")

# 初始化 PPIO 派欧云 API
PPIO_API_KEY = os.getenv("PPIO_API_KEY", "")
PPIO_BASE_URL = os.getenv("PPIO_BASE_URL", "https://api.ppinfra.com/v3/openai")
PPIO_MODEL = os.getenv("PPIO_MODEL", "qwen/qwen-2.5-72b-instruct") # 请替换为你实际使用的模型名称

client = AsyncOpenAI(
    api_key=PPIO_API_KEY,
    base_url=PPIO_BASE_URL
) if PPIO_API_KEY else None

# 伪装的 User-Agent 防反爬
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

async def analyze_post_with_ai(title: str, content: str, top_comments: list):
    """调用 PPIO 派欧云接口概括帖子内容和生成标签"""
    if not client:
        return {"summary": "（未配置 PPIO_API_KEY，无法生成摘要）", "tags": ["No AI", "API Key Missing"]}

    # 截断长文本，避免超出 Token 限制
    content_preview = content[:800] + ("..." if len(content) > 800 else "")
    comments_text = "\n".join([f"- {c}" for c in top_comments[:10]])
    comments_preview = comments_text[:1000]

    prompt = f"""
    请作为一位专业的 Reddit 社区分析师，分析以下 r/LocalLLaMA 的帖子。
    【标题】: {title}
    【正文】: {content_preview}
    【前排评论】: 
    {comments_preview}

    请完成：
    1. 用一句话（不超过 50 个字）概括该帖子讨论的核心话题。
    2. 提取 3-5 个精准的英文或中文关键词标签（Tags）。

    请严格按照以下 JSON 格式输出结果，不要包含任何多余的解释或 Markdown 代码块包裹：
    {{
        "summary": "一句话概括",
        "tags": ["Tag1", "Tag2", "Tag3"]
    }}
    """
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = await client.chat.completions.create(
                model=PPIO_MODEL,
                messages=[
                    {"role": "system", "content": "You are a helpful assistant that strictly outputs valid JSON only."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                timeout=45.0  # 增加超时时间
            )
            
            # 尝试解析大模型返回的内容
            content = response.choices[0].message.content.strip()
            # 清理可能存在的 markdown code block
            if content.startswith("```json"):
                content = content[7:]
            if content.startswith("```"):
                content = content[3:]
            if content.endswith("```"):
                content = content[:-3]
                
            result = json.loads(content.strip())
            return result
        except Exception as e:
            error_str = str(e)
            if "429" in error_str or "RATE_LIMIT" in error_str:
                print(f"触发 PPIO 限流 (第 {attempt + 1}/{max_retries} 次重试)，等待 12 秒...")
                await asyncio.sleep(12)
                continue
            print(f"AI Analysis Error: {e}")
            return {"summary": f"AI 分析失败 ({type(e).__name__})", "tags": ["Error"]}
    
    return {"summary": "AI 分析失败 (触发频控限制，请稍后再试)", "tags": ["Rate Limit"]}

from datetime import datetime

@app.get("/api/analyze")
async def analyze_reddit(start_date: str = "", end_date: str = "", limit: int = 100):
    """SSE 接口：流式返回爬取和分析的帖子数据"""
    async def event_generator():
        # 解析日期为 Unix 时间戳
        try:
            start_ts = int(datetime.strptime(start_date, "%Y-%m-%d").timestamp())
            end_dt = datetime.strptime(end_date, "%Y-%m-%d")
            # 结束日期应该包含该天的最后那一秒
            end_ts = int(end_dt.replace(hour=23, minute=59, second=59).timestamp())
        except ValueError:
            yield f"data: {json.dumps({'type': 'error', 'message': '日期格式错误，请使用 YYYY-MM-DD'})}\n\n"
            return

        # 发送初始化信息
        yield f"data: {json.dumps({'type': 'status', 'message': f'正在请求 r/LocalLLaMA ({start_date} 至 {end_date}) 的热帖列表...'})}\n\n"
        
        # 智能选择合适的时间范围 (t参数)
        now_ts = int(datetime.now().timestamp())
        days_ago = (now_ts - start_ts) / (24 * 3600)
        
        if days_ago <= 1:
            time_filter = "day"
        elif days_ago <= 7:
            time_filter = "week"
        elif days_ago <= 31:
            time_filter = "month"
        elif days_ago <= 365:
            time_filter = "year"
        else:
            time_filter = "all"
        
        # 为了尽量覆盖范围，我们多抓取一些（Reddit 最大限制为 100）
        url = f"https://www.reddit.com/r/LocalLLaMA/top.json?t={time_filter}&limit=100"
        
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as http_client:
            try:
                # 带重试机制的 Reddit 主请求
                for _ in range(3):
                    res = await http_client.get(url, headers=HEADERS)
                    if res.status_code == 429:
                        reset_time = int(res.headers.get("x-ratelimit-reset", 60))
                        yield f"data: {json.dumps({'type': 'status', 'message': f'Reddit 官方接口限流，需等待 {reset_time} 秒...'})}\n\n"
                        await asyncio.sleep(reset_time + 1)
                        continue
                    break
                
                if res.status_code != 200:
                    yield f"data: {json.dumps({'type': 'error', 'message': f'Reddit API 拒绝请求 (Status: {res.status_code})。可能被限流了，请稍后再试。'})}\n\n"
                    return
                
                all_posts_data = res.json().get("data", {}).get("children", [])
                
                # 本地根据 Unix 时间戳进行精确过滤
                filtered_posts = []
                for item in all_posts_data:
                    post = item["data"]
                    created_utc = post.get("created_utc", 0)
                    if start_ts <= created_utc <= end_ts:
                        filtered_posts.append(item)
                
                # 按照点赞数(热度)从高到低排序，并截取请求的数量
                filtered_posts.sort(key=lambda x: x["data"].get("score", 0), reverse=True)
                filtered_posts = filtered_posts[:limit]
                
                total_posts = len(filtered_posts)
                
                if total_posts == 0:
                    yield f"data: {json.dumps({'type': 'error', 'message': f'在选定时间范围内未找到相关热帖。受限于 Reddit 官方 API 机制，我们只能从 {time_filter} 的 Top 100 中进行筛选。'})}\n\n"
                    return

                yield f"data: {json.dumps({'type': 'status', 'message': f'成功筛选出 {total_posts} 个帖子。开始深度抓取与 AI 分析...'})}\n\n"
                
                for idx, post_item in enumerate(filtered_posts):
                    post = post_item["data"]
                    post_id = post.get("id")
                    title = post.get("title", "")
                    content = post.get("selftext", "")
                    upvotes = post.get("score", 0)
                    num_comments = post.get("num_comments", 0)
                    permalink = f"https://www.reddit.com{post.get('permalink', '')}"

                    # 发送当前处理进度
                    yield f"data: {json.dumps({'type': 'progress', 'current': idx + 1, 'total': total_posts, 'title': title})}\n\n"

                    # 抓取评论
                    top_comments = []
                    comments_url = f"https://www.reddit.com/r/LocalLLaMA/comments/{post_id}.json?sort=top"
                    try:
                        c_res = await http_client.get(comments_url, headers=HEADERS)
                        if c_res.status_code == 429:
                            reset_time = int(c_res.headers.get("x-ratelimit-reset", 60))
                            yield f"data: {json.dumps({'type': 'status', 'message': f'抓取评论时触发 Reddit 限流，等待 {reset_time} 秒...'})}\n\n"
                            await asyncio.sleep(reset_time + 1)
                            c_res = await http_client.get(comments_url, headers=HEADERS)
                            
                        if c_res.status_code == 200:
                            c_data = c_res.json()
                            if len(c_data) > 1:
                                comments_list = c_data[1].get("data", {}).get("children", [])
                                for c in comments_list:
                                    c_body = c.get("data", {}).get("body")
                                    if c_body and c_body != "[deleted]":
                                        top_comments.append(c_body)
                                    if len(top_comments) >= 10:
                                        break
                    except Exception as e:
                        print(f"Fetch comments error for {post_id}: {e}")
                    
                    # AI 分析
                    ai_result = await analyze_post_with_ai(title, content, top_comments)
                    
                    # 降低并发，避免触发 Reddit 429 并且适当减缓 PPIO 免费层 5 RPM 限制的压力
                    await asyncio.sleep(2)

                    # 组装返回给前端的最终卡片数据
                    card_data = {
                        "type": "post",
                        "data": {
                            "id": post_id,
                            "title": title,
                            "url": permalink,
                            "content": content,
                            "upvotes": upvotes,
                            "num_comments": num_comments,
                            "summary": ai_result.get("summary", ""),
                            "tags": ai_result.get("tags", []),
                            "top_comments": top_comments
                        }
                    }
                    
                    yield f"data: {json.dumps(card_data)}\n\n"

                yield f"data: {json.dumps({'type': 'done', 'message': '全部分析完成！'})}\n\n"
            
            except Exception as e:
                yield f"data: {json.dumps({'type': 'error', 'message': f'发生未知错误: {str(e)}'})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8008, reload=True)
