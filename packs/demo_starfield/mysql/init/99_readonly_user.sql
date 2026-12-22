-- simulated: true；模板，不由静态构建器或检查器执行。
-- ${...} 表示运行时环境变量，不是SQL会自动展开的变量。
-- 请用参数化的管理工具安全注入；不要在命令行或日志中打印口令。
-- 只在另建的独立测试实例使用，禁止对现有3307运行。
CREATE USER '${STARFIELD_RO_USER}'@'${STARFIELD_RO_HOST}'
  IDENTIFIED BY '${STARFIELD_RO_PASSWORD}';
GRANT SELECT, SHOW VIEW ON `starfield_cfg`.*
  TO '${STARFIELD_RO_USER}'@'${STARFIELD_RO_HOST}';
