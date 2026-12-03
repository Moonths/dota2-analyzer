FROM node:22-alpine AS build
WORKDIR /app
# 带上 lockfile: 版本锁定, 且 package*.json 没变时这一层直接走缓存
COPY package.json package-lock.json ./
# 阿里云 npm 镜像, 同 backend/Dockerfile 用 PyPI 镜像的原因: ECS 访问国外源容易超时
RUN npm install --registry=https://registry.npmmirror.com
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
