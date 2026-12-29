# One image runs the sample shop, the dashboard and the pytest + Playwright suite (browsers included).
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

ENV HOST=0.0.0.0 \
    SHOP_PORT=5300 \
    DASHBOARD_PORT=5310 \
    BASE_URL=http://127.0.0.1:5300 \
    SHOP_TEST_HOOKS=1 \
    SHOP_FAULTS=cart-total-rounding,promo-expired-accepted,email-label-missing,flaky-cart-badge \
    PYTHON=python \
    PYTHONUNBUFFERED=1

EXPOSE 5300 5310
VOLUME ["/app/data"]
CMD ["bash", "scripts/start.sh"]
