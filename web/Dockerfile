# Dolphin web app: build the React app with Node, then serve the static
# files with nginx. nginx also forwards /api/ to the FastAPI service, so the
# browser talks to one origin and the API needs no CORS settings.
FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY tsconfig.json vite.config.js index.html ./
COPY src src
# DEV/DEMO ONLY: VITE_DEMO=1 shows the test logins on the sign-in screen. Build ship images with VITE_DEMO=0.
ARG VITE_DEMO=0
ENV VITE_DEMO=$VITE_DEMO
RUN npm run build

FROM nginx:1.27-alpine
# Where nginx forwards /api/ requests. Override in docker-compose.yml.
ENV API_URL=http://api:8000
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 80
