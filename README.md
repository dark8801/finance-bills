# 财务报单管理系统

基于 Docker 的轻量级财务报单管理应用，支持多用户上传。

## 功能特点

- 多用户登录，admin 管理员可添加/删除用户
- 手动输入报单名称，照片按名称重命名保存
- 按日期自动分类：每天的照片放到 YYYY/MM/DD 文件夹中
- 可选择上传日期（默认当天）
- 按日期浏览、按名称搜索
- 支持删除报单
- 响应式设计，手机端体验友好
- 数据完全存储在 NAS 本地

## 目录结构说明

报单按以下结构存储在 NAS 上：

```
/volume1/jmcw/
├── 2025/
│   ├── 05/
│   │   ├── 24/
│   │   │   ├── 报单名称.jpg
│   │   │   └── 另一个报单.png
│   │   └── 25/
│   │       └── ...
│   └── 06/
│       └── ...
└── 2026/
    └── ...
```

## 部署步骤

### 1. 将项目文件夹复制到 NAS

通过 NAS 文件管理器或 SMB 共享，将项目文件夹上传到 NAS：

```
/volume2/docker/finance-bills/
```

### 2. SSH 登录 NAS 并构建启动

```bash
cd /volume2/docker/finance-bills
docker compose up -d --build
```

### 3. 访问应用

浏览器打开：`http://NAS的IP地址:5100`

## 默认账户

- 管理员：**admin** / **jmcw**
- 管理员可在系统中添加更多用户

## 端口说明

- 默认端口：**5100**（可在 docker-compose.yml 中修改）

## 数据备份

- **报单文件**：`/volume1/jmcw/` 目录
- **数据库**：`/volume2/docker/finance-bills/data/finance.db`
