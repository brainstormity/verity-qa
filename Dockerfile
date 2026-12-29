# One image runs the sample shop, the dashboard and Playwright (browsers included in the base image).
FROM mcr.microsoft.com/playwright:v1.66.1-noble

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

ENV HOST=0.0.0.0 \
    SHOP_PORT=5300 \
    DASHBOARD_PORT=5310 \
    BASE_URL=http://127.0.0.1:5300 \
    SHOP_TEST_HOOKS=1 \
    SHOP_FAULTS=cart-total-rounding,promo-expired-accepted,email-label-missing,flaky-cart-badge \
    NODE_OPTIONS=--disable-warning=ExperimentalWarning

EXPOSE 5300 5310
VOLUME ["/app/data"]
CMD ["bash", "scripts/start.sh"]
