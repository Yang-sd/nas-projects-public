-- One business database, isolated schemas. The application role is the
-- POSTGRES_USER supplied to the container and owns these schemas.
CREATE SCHEMA IF NOT EXISTS account_center;
CREATE SCHEMA IF NOT EXISTS gantt;
CREATE SCHEMA IF NOT EXISTS news;
CREATE SCHEMA IF NOT EXISTS ai_hub;
CREATE SCHEMA IF NOT EXISTS face_swap;
CREATE SCHEMA IF NOT EXISTS novel;
CREATE SCHEMA IF NOT EXISTS model_hub;
CREATE SCHEMA IF NOT EXISTS ideas;

GRANT USAGE, CREATE ON SCHEMA account_center, gantt, news, ai_hub, face_swap, novel, model_hub, ideas TO CURRENT_USER;

COMMENT ON SCHEMA account_center IS '统一账号中心：用户、会话、审计';
COMMENT ON SCHEMA gantt IS '资源规划 Gantt 业务表';
COMMENT ON SCHEMA news IS '全球新闻采集、翻译、Codex 解读与运营数据';
COMMENT ON SCHEMA ai_hub IS '本地 AI 多模型中台任务与用量';
COMMENT ON SCHEMA face_swap IS 'AI 换脸任务和创作记录';
COMMENT ON SCHEMA novel IS 'AI 小说项目数据';
COMMENT ON SCHEMA model_hub IS '本地多模型中台配置和运行记录';
COMMENT ON SCHEMA ideas IS 'Ideas 工作台数据';
