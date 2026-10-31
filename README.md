# script-review-market（私有市场）

内部私有插件市场，只放一个插件：**剧本审核专家**（script-review-expert）。

订阅本市场需要发布方提供的专属链接，链接本身就代表授权；没有链接装不上，被回收链接后也拿不到更新。

---

## 一、安装（使用者看这里）

### 第 1 步：拿到你的专属市场链接

发布方会私聊发你一条形如：

```
https://oauth2:github_pat_xxxxxxxx@github.com/你的账号/script-review-market.git
```

这条链接是你的身份凭证，**不要转发给别人**。

### 第 2 步：在 WorkBuddy 里添加市场

1. 打开 WorkBuddy，左下角 **插件 / 技能** 入口 → 顶部切到 **市场**
2. 点右上角 **管理市场** → **添加市场**
3. 「市场源」框里粘贴上面那条链接，点确定
4. 等待提示「添加市场 script-review-private 成功」

如果提示添加失败：把链接原样复制，检查有没有漏字符、有没有被聊天软件加空格或换行。

### 第 3 步：安装专家

1. 市场列表里会出现 **剧本审核专家**
2. 点安装
3. 回到对话，左下角 **专家** → 选「剧本审核专家」

### 第 4 步：第一次使用，配你自己的 Key

选专家后说一句「帮我全本审核这份剧本」并附上剧本文件，专家会引导你：

- 如果你还没有 OpenAI Key：会告诉你怎么申请
- 把 Key 发给它，它会存到你本机 `~/.script-review/.env`（权限 600，只在你电脑上）

**Key 由你自己出，费用算在你自己的 OpenAI 账号里。**

---

## 二、更新（使用者看这里）

发布方更新审核词或规则后：

1. 打开 **管理市场** → 找到 `script-review-private`
2. 点 **刷新**（或等客户端自动更新）
3. 插件有版本变化时，在插件页点 **更新**

不需要重新下载安装包。

---

## 三、维护（发布方看这里）

### 改内容

```bash
cd private-marketplace
# 改 plugins/script-review-expert/... 下的文件
# 改了 plugin.json 的 version 字段再提交，否则客户端不认为有新版本
git add -A
git commit -m "update: 调整二卡审核词"
git push
```

### 发版规则

- 改动内容 → 必须同步改 `plugins/script-review-expert/.codebuddy-plugin/plugin.json` 里的 `version`
- 版本号用 `1.0.1` 这种三段式，只增不减

### 加人 / 踢人

- **加人**：GitHub 仓库 → Settings → Developer settings → Personal access tokens → Fine-grained tokens → 新建一个只授权本仓库、只读 Contents 的 token，把链接发给对方
- **踢人**：删掉那个人的 token，他下次刷新就拿不到内容了

### 打包成 zip（备用分发方式）

```bash
cd private-marketplace
zip -qr ../script-review-market.zip . -x "*.DS_Store" -x ".git/*"
```

zip 可放到任意 https 直链，在「添加市场」里填 zip 地址。缺点是撤不了权，只适合临时应急。

---

## 四、目录结构

```
.codebuddy-plugin/marketplace.json   市场清单（插件列表、版本）
plugins/script-review-expert/        插件本体
  .codebuddy-plugin/plugin.json      插件清单（名称、版本、专家信息）
  agents/                            专家人设
  avatars/                           头像
  skills/script-review/              技能实现
    SKILL.md                         技能说明与执行流程
    scripts/                         审核主程序、流程分级、策略校验
    rubrics/                         四份审核词（选题/一卡/二卡/全本）
    rules/                           规则包
    policy/                          签名策略包（配额、口令、护栏）
    gateway/                         本地网关（唯一持 Key 的进程）
```

## 五、注意

- 仓库必须保持 **private**。转 public 等于对所有人生效，且撤回困难。
- 仓库里不要放任何真实的 `OPENAI_API_KEY`、`signing.key`。
- `policy/policy.bundle` 含配额与口令哈希，属于内部资料，不对外。
