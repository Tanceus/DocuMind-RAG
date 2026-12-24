FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html vite.config.js ./
COPY src ./src
RUN npm run build

FROM nginx:1.27-alpine
# Only these names are replaced in the template, so nginx variables stay intact.
ENV NGINX_ENVSUBST_FILTER="^(TRUSTED_PROXY|API_UPSTREAM)$" \
    TRUSTED_PROXY=127.0.0.1 \
    API_UPSTREAM=http://api:8000
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
