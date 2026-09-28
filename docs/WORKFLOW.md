# 协作开发指南（新人版）

> **适用对象**：从没用过 Git / GitHub 的成员。读完这一份就能参与开发。
>
> **本文负责**：概念解释、具体命令、常见报错、出错后怎么救。
> **团队规范**（分支模型、提交格式、文件归属、红线）见 [`../README.md`](../README.md) 第二节。
>
> 建议顺序：先通读第一、二节建立概念，然后照着第四节走一遍完整流程。

---

## 目录

1. [三个必须先理解的概念](#一三个必须先理解的概念)
2. [四个区域（最重要的一张图）](#二四个区域最重要的一张图)
3. [命令速查](#三命令速查)
4. [完整协作流程（从零到合并）](#四完整协作流程从零到合并)
5. [Pull Request 是什么](#五pull-request-是什么)
6. [报错翻译表](#六报错翻译表)
7. [撤销与救火速查](#七撤销与救火速查)
8. [新人第一天清单](#八新人第一天清单)
9. [绝对不要做的事](#九绝对不要做的事)

---

## 一、三个必须先理解的概念

命令是可以查的，概念不理解就永远在瞎敲。先花五分钟把这三件事搞明白。

### 1.1 你有两份仓库，不是一份

| | 在哪里 | 作用 |
|---|---|---|
| **本地仓库** | 你电脑上的 `.git` 隐藏文件夹 | 你干活的地方 |
| **远程仓库** | GitHub 上的网页 | 大家交换成果的地方 |

这两份**互相独立**，各自保存着完整的提交历史。所谓「协作」，全部内容就是**在两份仓库之间同步提交**。

两个名词先记住：

- **`origin`** —— 远程仓库的默认昵称。就是个代号，意思是「那个 GitHub 上的副本」。你敲 `git push origin`，就是「推到那个副本去」。
- **`main`** —— 主分支的名字。它是团队的「正式版本」，永远保持可运行。

### 1.2 提交（commit）= 游戏存档

每次 `git commit`，等于**给整个项目拍一张快照存档**。每次存档都有：

- 一串唯一编号（你看到的 `3b5d594` 是编号前 7 位）
- 记录是谁、什么时候存的
- 记录这次相比上次改了什么

所以 Git 保存的**不是「文件差异」，而是「整个项目在那一刻的完整状态」**。

这带来一个巨大的好处：**你可以回到任何一个存档**。改坏了不怕，回退就行。

### 1.3 分支（branch）= 一条平行的存档线

**`main` 不是一个文件夹，它只是一个指向最新存档的标签。**

当你执行 `git switch -c feature/xxx`，Git 做的事情非常轻量：**新起一个标签指向当前存档，然后把你的位置挪过去**。之后你在这个分支上的所有提交，都只挂在这条新线上，`main` 完全不受影响。

这个理解非常重要，因为它解释了为什么：

- **开分支是零成本的**，想开就开
- **不该直接在 `main` 上改东西** —— 在 `main` 上改，等于直接在团队的正式版本上动手
- **在自己的分支上可以放心大胆地改** —— 改烂了大不了把这条线删掉重来

---

## 二、四个区域（最重要的一张图）

新手九成的困惑来自没搞清这个流程。**你编辑的文件不会直接进仓库，中间隔着两道关：**

```
① 工作区  ──git add──►  ② 暂存区  ──git commit──►  ③ 本地仓库  ──git push──►  ④ GitHub
 你正在编辑的文件         这次要提交的清单           存档历史               云端副本
```

### 为什么要中间那个「暂存区」？

因为它让你**挑选**这次提交包含哪些改动。

举个实际例子：你同时改了三个文件——一个是修 bug，一个是加新功能，还有一个是调格式。你可以只 `git add` 修 bug 那个文件，先把它提交掉：

```
git add app/storage/json_repo.py
git commit -m "fix(storage): 修复历史记录排序错误"
```

然后剩下两个再分两次提交。这样**每个提交对应一件清楚的事**，将来出问题时能精准定位是哪个提交引入的。

反过来，如果你 `git add .` 把所有改动一把梭，那这次提交就成了一坨混合物，谁也说不清里面有什么。

### 反方向的箭头（撤销用）

```
④ GitHub  ──git pull──►  ③ 本地仓库            把别人的新存档拉下来
③ 本地仓库  ──git reset──►  ② 暂存区            把存档退回，改动还留着
② 暂存区   ──git restore --staged──►  ① 工作区   取消暂存，文件内容不动
① 工作区   ──git restore──►  垃圾桶             真的丢掉文件改动（危险）
```

---

## 三、命令速查

| 命令 | 在哪两个区域之间 | 人话解释 |
|---|---|---|
| `git status` | 只看不动 | 「我现在什么状态？」**最常用，随时都能敲** |
| `git diff` | 只看不动 | 「具体改了哪几行？」 |
| `git diff --cached` | 只看不动 | 「我已经暂存的改动是哪些？」 |
| `git log --oneline` | 只看不动 | 存档历史列表 |
| `git log --oneline --graph --all` | 只看不动 | 带分支线的历史图 |
| `git switch main` | 移动位置 | 站到 `main` 这条线上 |
| `git switch -c feature/xxx` | 新建线并站上去 | `-c` = create |
| `git add 文件名` | ① → ② | 把改动放进「这次要提交的清单」 |
| `git commit -m "说明"` | ② → ③ | 拍快照存档 |
| `git push` | ③ → ④ | 上传本地新存档到 GitHub |
| `git pull` | ④ → ③ | 下载 GitHub 的新存档并合并进来 |
| `git fetch` | ④ → ③（只看） | 只下载，**不改动工作区**。安全，随时能敲 |
| `git merge main` | 合并两条线 | 把 `main` 的新东西并进你当前的分支 |
| `git branch` | 只看不动 | 列出本地分支，星号是当前所在 |
| `git branch -vv` | 只看不动 | 列出分支及其对应的远程分支 |

两个容易混淆的点：

- **`git pull` = `git fetch` + `git merge`**。不确定的时候先敲 `git fetch`（只看不动），看完再决定。
- **老教程里的 `git checkout`**：新版本推荐拆成 `git switch`（切分支）和 `git restore`（撤销改动）。`checkout` 仍然可用，只是它一个命令干了太多不同的事，容易搞混。看到别慌，知道是同一类操作就行。

---

## 四、完整协作流程（从零到合并）

下面假设你要实现一个新功能（对应 GitHub 上的 Issue #20）。

### 第 1 步：把主干更新到最新

```powershell
git switch main
git pull
```

**为什么必须先做**：你可能已经好几天没同步了，同事合了好几个 PR 进 `main`。**必须从最新的基础上开工**，否则做完了才发现和别人改了同一块，冲突会非常麻烦。

**你会看到**：

```
Already up to date.
```
说明没人在这之后推过东西，本地已经最新。这是正常输出。

或者：

```
Updating 3b5d594..a1b2c3d
Fast-forward
 app/agents/reviewer.py | 12 ++++++------
 1 file changed, 6 insertions(+), 6 deletions(-)
```

`Fast-forward`（快进）是好事，表示你本地 `main` 没有自己的提交，Git 直接把标签往前挪，不会产生多余的合并提交。

### 第 2 步：开一条属于你的分支

```powershell
git switch -c feature/20-brand-profile
```

命名规则是 `类型/编号-简述`：

| 类型 | 什么时候用 | 例子 |
|---|---|---|
| `feature/` | 加新功能 | `feature/20-brand-profile` |
| `fix/` | 修 bug | `fix/23-image-timeout` |
| `docs/` | 改文档 | `docs/workflow-guide` |
| `refactor/` | 重构，不改变功能 | `refactor/decouple-agents` |

再敲一次 `git status`，你会看到：

```
On branch feature/20-brand-profile
nothing to commit, working tree clean
```

**注意没有「和远程对比」那一行了** —— 因为这条分支刚建，GitHub 上还不存在。**这说明你已经在自己的线上，接下来怎么折腾都不会影响 `main`。**

### 第 3 步：写代码，随时测试

```powershell
python -m pytest -p no:cacheprovider
```

改动比较大时，也跑一下端到端检查：

```powershell
python scripts/smoke_test.py
```

**养成习惯：提交之前先让测试通过。** 不要把坏掉的代码推上去。

### 第 4 步：提交（会重复很多次）

```powershell
git status
git diff
```

**先看这两条**，确认自己要提交的确实是这些内容——这一步能挡掉绝大多数误提交（比如把调试代码、临时文件、`.env` 带进去）。

然后：

```powershell
git add app/agents/brand.py app/models/brand.py
git commit -m "feat(brand): 新增品牌一致性 Agent"
```

> **好消息**：因为团队用 Squash merge（见第五节），你在自己分支上提交时**完全不用纠结提交信息写得完不完美**。写「改了一下」「先存一版」都没关系——合并进 `main` 时会被压成一条干净的提交。
>
> 所以：**频繁提交，大胆存档。** 存档越多，出错时越容易回退。

提交信息格式是 `类型(范围): 描述`，类型用 `feat` / `fix` / `docs` / `refactor` / `test` / `chore`。

### 第 5 步：推送到 GitHub

```powershell
git push -u origin feature/20-brand-profile
```

拆开看这串东西：

```
git push  -u  origin  feature/20-brand-profile
   ↑      ↑     ↑              ↑
 推送   记住    远程昵称      要推送的分支名
       对应关系
```

`-u` 是 `--upstream` 的缩写，意思是「**记住：我这条本地分支对应远程的那条分支**」。

记住之后，你在这条分支上以后**只敲 `git push` 就行**，不用再写后面那一长串。这就是第一次必须带 `-u` 的原因。

**注意：推上去只代表「你的分支出现在 GitHub 上了」，还没有进 `main`。**

### 第 6 步：开 Pull Request（在网页上操作）

推送完成后打开仓库首页，会看到一条黄色提示 **Compare & pull request**，点它。

按 README 的 PR 模板写清三件事：改了什么、怎么验证、影响面（是否改了共享契约文件）。写 `Closes #20` 可以在合并时自动关闭对应 Issue。

### 第 7 步：合并后清理本地

同事审查通过、你点了合并按钮之后，回到本地：

```powershell
git switch main
git pull
git branch -d feature/20-brand-profile
```

**为什么最后一步要删分支**：功能已经在 `main` 里了，本地这条分支没用了。`-d` 删掉的只是那个**标签**，所有存档都还在历史里，不会丢任何东西。

### 附：中途同步别人的改动

你在自己分支上写了一半天，同事已经合并了几个 PR 进 `main`。需要把那些改动同步过来：

```powershell
git switch main
git pull
git switch feature/20-brand-profile
git merge main
```

GitHub 的 PR 页面上有个 **Update branch** 按钮，效果等同于上面三条命令。

**为什么用 `merge` 而不是 `rebase`**：`rebase` 会改写提交编号，之后必须 `git push -f` 才能推上去。新手在这个操作上丢代码的概率很高。`merge` 多产生一个合并提交，但**绝对安全**。

---

## 五、Pull Request 是什么

**PR（Pull Request）= 一张「申请把我的分支合并进 main」的申请表。**

名字有点反直觉——它叫 Pull（拉），实际却是请求 **merge（合并）**。这是历史遗留命名，别纠结。

流程是：你提出申请 → 同事在网页上看到你的全部改动 → 可以逐行评论、提问 → 没问题就点合并。

### 为什么一定要走 PR，不能直接推 main

四个理由：

1. **审查**：别人能拦下你的错误。新手一定会写出有问题的代码，这很正常，PR 就是让问题在进入 `main` 之前被发现。
2. **讨论留痕**：「这个字段为什么这么设计？」的对话会永久留在 PR 里，三个月后还有人能查到原因。
3. **自动检查**：以后接上自动测试，测试不通过就合不了。
4. **工作量证明**：答辩和论文里，PR 记录 + Issue 记录是实打实的工作证据。

而且 `main` 开了分支保护之后，**你想直接推也推不上去**，GitHub 会直接拒绝。

### 三个合并选项，选 Squash merge

点合并按钮时 GitHub 会问你要哪种方式：

| 选项 | 效果 | 建议 |
|---|---|---|
| Create a merge commit | 保留你分支上的**每一个**提交，再加一个合并提交。历史会很乱 | ✗ |
| **Squash and merge** | 把你分支上的 N 个提交**压成 1 个**放进 main | ✅ 用这个 |
| Rebase and merge | 把你的提交逐条搬到 main 上，改写提交编号 | ✗ |

举例：你在分支上提交了 5 次（「写了一半」「修个错字」「再改改」…），Squash 之后 `main` 上只多出**一条**干净利落的提交。

**这正是你在自己分支上可以随便提交的原因**——合并时会压平，所以不必纠结。

---

## 六、报错翻译表

把下面这些当成「黑话翻译」，看到不要慌。

### `! [rejected] main -> main (fetch first)`

**人话**：GitHub 上有你本地没有的提交，Git 拒绝让你覆盖，怕你无意中抹掉别人的工作。

**为什么是保护机制**：如果允许随便覆盖，同事辛苦写的代码就没了。

**怎么办**：先 `git pull` 把远程的合并进来，再 `git push`。

### `fatal: refusing to merge unrelated histories`

**人话**：你本地和远程是两个**各自独立**建起来的仓库，Git 找不到共同祖先，不知道从哪合。

**怎么办**：`git merge origin/main --allow-unrelated-histories`，`--allow` 就是「我知道它们没关系，照合」。

### `CONFLICT (content): Merge conflict in 某文件`

**人话**：你和别人改了**同一个文件的同一区域**，Git 判断不了该留哪个，需要人来决定。

**这不是出错**，是正常协作现象。打开那个文件会看到：

```
<<<<<<< HEAD
你这边的代码
=======
main 上的代码
>>>>>>> main
```

处理步骤：

1. 手工编辑，**把 `<<<<<<<`、`=======`、`>>>>>>>` 这三行标记删掉**，留下正确的代码（可以两边都要，也可以只要一边，也可以自己改写）
2. 保存文件
3. `git add 那个文件`
4. `git commit`

想整个放弃这次合并、回到合并之前：

```powershell
git merge --abort
```

### `nothing to commit, working tree clean`

**人话**：没有任何待提交的改动。通常是你忘了保存文件，或者已经提交过了。

**这不是错误。**

### `error: src refspec xxx does not match any`

**人话**：Git 找不到你写的那个分支名。

**常见原因**：多条命令被粘到了同一行（比如 `git push origin v0.3.0git push -u origin main`），Git 把 `v0.3.0git`、`push` 这些当成了分支名。

**怎么办**：一行一行粘。敲完一条，等命令行回到 `PS D:\...>` 提示符，再粘下一条。

### `Your branch is behind 'origin/main' by N commits`

**人话**：远程有 N 个新提交你还没拉下来。

**这不是错误**，是提醒。`git pull` 一下就好。

### `Permission denied` / `Authentication failed`

**人话**：认证没过。

**怎么办**：确认用的是 **Personal Access Token** 而不是 GitHub 登录密码（GitHub 在 2021 年 8 月就移除了密码认证）。本机已配置 Git Credential Manager，正常情况下会自动弹浏览器让你登录。

---

## 七、撤销与救火速查

**这一节请收藏。** 新手最需要的不是「怎么用对」，而是「搞错了怎么救」。

| 你干了什么 | 怎么救 | 危险度 |
|---|---|---|
| 改了文件想丢弃改动 | `git restore 文件名` | 改动会永久丢失 |
| `git add` 多了，取消暂存 | `git restore --staged 文件名` | 安全，文件内容不动 |
| 提交信息写错，**且未推送** | `git commit --amend -m "新信息"` | 安全 |
| 漏了文件，**且未推送** | `git add 漏的文件` 然后 `git commit --amend` | 安全 |
| 最后一次提交整个不要了，**且未推送** | `git reset --soft HEAD~1` | 安全，改动保留在工作区 |
| 已推送才发现错 | `git revert <提交编号>` 生成一个反向提交 | 安全 |
| 不小心直接在 main 上改了 | 见下方专用步骤 | — |
| 合并到一半想放弃 | `git merge --abort` | 安全 |

### 「不小心在 main 上改了」的标准救法

```powershell
git switch -c feature/tmp-mychange
git switch main
git reset --hard origin/main
```

第一条把你的改动带到一条新分支上，后两条让 `main` 回到和远程完全一致的状态。**改动不会丢**，都在那条临时分支上。

### ⚠️ 一条铁律

**已经推送的提交，绝对不要用 `git reset` 或 `rebase` 去改，要用 `git revert`。**

原因：`reset` / `rebase` 会**重写历史**，让提交编号变化。如果同事已经拉取过那些提交，他们的仓库和远程就对不上了，会引发一连串麻烦。而 `revert` 是「**新增一个反向提交来抵消**」，历史不变，所有人都能正常同步。

---

## 八、新人第一天清单

### 第 1 步：克隆仓库

```powershell
git clone https://github.com/zhuimengying/VisionCrew-Agent-for-OPC-Marketing-Automation.git
cd VisionCrew-Agent-for-OPC-Marketing-Automation
```

### 第 2 步：装依赖

```powershell
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

### 第 3 步：跑起来

```powershell
$env:PYTHONIOENCODING="utf-8"
uvicorn app.main:app --reload
```

打开 <http://127.0.0.1:8000>，点「生成营销方案」。

**看到 5 张 Agent 卡片 + 3 张平台素材卡片、评分 84、图片是绿色占位图，就说明环境完全正常。**

> 绿色占位图和固定 84 分是**演示模式**的表现，不是故障。仓库里没有 `.env`（刻意不提交），没有密钥时系统自动降级为演示数据——这样任何人都能在零配置下跑通完整流程。

### 第 4 步：跑测试确认环境

```powershell
python -m pytest -p no:cacheprovider
```

应该看到 **109 passed**。

### 第 5 步：配置 Git 身份（只需一次）

```powershell
git config --global user.name "你的名字"
git config --global user.email "你的邮箱"
```

### 第 6 步：想要真实模型时才需要

```powershell
Copy-Item .env.example .env
```

然后编辑 `.env`，把 `DEMO_MODE` 改成 `false`，填上**你自己的** `LLM_API_KEY`。

> **`.env` 永远不会被提交**（已在 `.gitignore` 里）。**每个人用自己的密钥，绝对不要提交它。**

### 第 7 步：走一遍完整流程

找一个真正需要改的小地方（比如修个错别字），照第四节走一遍：

开分支 → 改 → 提交 → 推送 → 开 PR → 合并 → 删分支。

**走完这一遍，你就真正会用了。**

---

## 九、绝对不要做的事

1. **不要直接在 `main` 上改代码**，哪怕只改一行。先开分支。
2. **不要 `git add .` 一把梭**。逐个 `git add 具体文件`，提交前先 `git status` 看一眼。
3. **不要把密钥写进任何会被提交的文件**。`.env` 已被忽略，`.env.example` 是模板，里面永远只能是占位符。
4. **不要 `git push -f` 共享分支**。只在你确定没有别人在用这条分支时才用。
5. **不要用 `reset` / `rebase` 改已推送的提交**，用 `git revert`。
6. **不要在 `app/agents/` 里互相 import**。需要共享逻辑就放 `prompts.py` 或 `base.py`。
7. **不要用微信/QQ 传 `.py` 文件互相覆盖**，一律走 Git。
8. **不要一次粘多行命令**。一行一行来，等提示符回来再粘下一条。
9. ⚠️ **不要用 Windows PowerShell 直接编辑含中文的 UTF-8 文件**。PowerShell 5.1 默认用 ANSI 读写，会把中文变成乱码再写回去（本项目真踩过这个坑，一个测试文件被整篇写坏）。用编辑器改，或明确指定 `-Encoding UTF8` 读**和**写。

---

## 十、遇到问题怎么办

按这个顺序处理：

1. **先敲 `git status`**，看清自己在哪条分支、有什么改动。九成的问题看一眼就明白了。
2. **把完整报错复制下来**去搜，或发给项目领导人。**不要只看最后一行**——Git 的报错通常前面几行才是原因。
3. **不确定的命令，先敲 `git fetch`**（只下载不改动），而不是 `git pull`。
4. **实在乱了就停下**，把当前状态（`git status`、`git log --oneline --graph --all -10` 的输出）发给同事。**不要在不懂的情况下乱试命令**——`reset --hard`、`push -f`、`clean -fd` 这类命令可能让你的工作直接消失。

**卡住不是丢人的事，乱试命令才是。**
