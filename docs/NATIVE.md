# Apple Silicon 本机服务
在项目根目录执行。需要 Xcode 命令行工具、Python 环境和基础模型。
常规终端内逐项执行以下命令。
```sh
mkdir -p data/mysql-bin
curl -fL https://cdn.mysql.com/Downloads/MySQL-8.4/mysql-8.4.9-macos15-arm64.tar.gz -o data/mysql.tar.gz
echo '5e1e11782219f81e2246f64f5515af451c36c1167c8158760e17a6854e6e8971  data/mysql.tar.gz' | shasum -a 256 -c - && tar -xzf data/mysql.tar.gz -C data/mysql-bin --strip-components 1
curl -fL https://download.redis.io/releases/redis-7.4.6.tar.gz -o data/redis.tgz
echo '73b94484e00fb4c2440b490dc4021142fb0b6efc8b64c6329c10d24f0b531c99  data/redis.tgz' | shasum -a 256 -c - && tar -xzf data/redis.tgz -C data
make -C data/redis-7.4.6 -j4 redis-server
curl -fL https://corretto.aws/downloads/latest/amazon-corretto-21-aarch64-macos-jdk.tar.gz -o data/java.tar.gz
mkdir -p data/jdk
tar -xzf data/java.tar.gz --strip-components 1 -C data/jdk
./start-suite.command
```
