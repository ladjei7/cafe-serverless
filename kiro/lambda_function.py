"""
cafe-serverless-kiro  –  single Lambda function that serves the entire Cafe app.

Routing (API Gateway HTTP API, payload format 2.0, $default route):
  GET  /           -> Home page
  GET  /menu       -> Menu page (reads products from DynamoDB)
  POST /order      -> Process order, write to DynamoDB, show confirmation
  GET  /history    -> Order history (newest first)
  GET  /css/*      -> Serve static CSS packaged in the zip
  GET  /images/*   -> Serve static images packaged in the zip (base64)
  anything else    -> 404

Environment variables (optional overrides):
  PRODUCTS_TABLE  default: cafe-products-kiro
  ORDERS_TABLE    default: cafe-orders-kiro
  COUNTER_TABLE   default: cafe-orders-kiro  (same table, special item id=0)
"""

import base64
import html
import json
import logging
import mimetypes
import os
import pathlib
import urllib.parse
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

# ── Logging ──────────────────────────────────────────────────────────────────
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# ── DynamoDB ─────────────────────────────────────────────────────────────────
# Table names come from environment variables so they can be overridden
# without redeploying; fall back to the kiro-specific names.
PRODUCTS_TABLE = os.environ.get("PRODUCTS_TABLE", "cafe-products-kiro")
ORDERS_TABLE   = os.environ.get("ORDERS_TABLE",   "cafe-orders-kiro")

dynamodb   = boto3.resource("dynamodb", region_name="us-east-1")
prod_table = dynamodb.Table(PRODUCTS_TABLE)
ord_table  = dynamodb.Table(ORDERS_TABLE)

# ── Static-file base directory ────────────────────────────────────────────────
# Lambda unzips the deployment package into /var/task.
BASE_DIR = pathlib.Path("/var/task")


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════════

def _nav(active: str) -> str:
    """Return the shared navigation bar HTML, highlighting the active page."""
    pages = [("Home", "/"), ("Menu", "/menu"), ("Order History", "/history")]
    links = []
    for label, href in pages:
        cls = ' class="active"' if label == active else ""
        links.append(f'<a href="{href}"{cls}>{label}</a>')
    return '<div class="topnav">' + "".join(links) + "</div>"


def _header(title: str) -> str:
    """Return the shared HTML <head> + page header block."""
    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <title>Caf&eacute; {html.escape(title)}</title>
  <link rel="stylesheet" href="/css/styles.css">
  <link rel="stylesheet" href="/css/menu.css">
</head>
<body class="bodyStyle">
  <div id="header" class="mainHeader">
    <hr>
    <div class="center">Caf&eacute;</div>
  </div>
  <br>
  <hr>
"""


def _footer() -> str:
    """Return the shared HTML footer and closing tags."""
    return """
  <div id="Copyright" class="center">
    <h5>&copy; 2020, Amazon Web Services, Inc. or its Affiliates. All rights reserved.</h5>
  </div>
</body>
</html>"""


def _html_response(body: str, status: int = 200) -> dict:
    """Wrap an HTML string in an API Gateway HTTP API response dict."""
    return {
        "statusCode": status,
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "body": body,
    }


def _error_response(message: str, status: int = 500) -> dict:
    """Return a plain-text error response."""
    logger.error(message)
    return {
        "statusCode": status,
        "headers": {"Content-Type": "text/plain"},
        "body": message,
    }


def _parse_form_body(event: dict) -> dict:
    """
    Decode an application/x-www-form-urlencoded POST body.
    API Gateway HTTP API may base64-encode the body when isBase64Encoded is True.
    Returns a dict of {field: [value, ...]} (all values are lists).
    """
    raw = event.get("body") or ""
    if event.get("isBase64Encoded", False):
        raw = base64.b64decode(raw).decode("utf-8")
    return urllib.parse.parse_qs(raw, keep_blank_values=True)


def _next_order_number() -> int:
    """
    Atomically increment a counter item (order_number=0, attribute 'counter')
    in the orders table and return the new sequential order number.
    Using ADD on a DynamoDB UpdateItem guarantees atomicity with no race condition.
    """
    response = ord_table.update_item(
        Key={"order_number": 0},          # Reserved counter item (id=0)
        UpdateExpression="ADD #c :inc",
        ExpressionAttributeNames={"#c": "counter"},
        ExpressionAttributeValues={":inc": 1},
        ReturnValues="UPDATED_NEW",
    )
    return int(response["Attributes"]["counter"])


def _get_all_products() -> list:
    """
    Scan the products table and return items sorted by id (ascending).
    Products are small and infrequent; a full scan is acceptable here.
    """
    response = prod_table.scan()
    items = response.get("Items", [])
    # DynamoDB Scan may paginate; exhaust all pages.
    while "LastEvaluatedKey" in response:
        response = prod_table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    # Sort by numeric id.
    return sorted(items, key=lambda x: int(x["id"]))


def _get_all_orders() -> list:
    """
    Scan the orders table and return all real orders (order_number > 0),
    sorted by order_number descending (newest first).
    """
    response = ord_table.scan()
    items = response.get("Items", [])
    while "LastEvaluatedKey" in response:
        response = ord_table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    # Exclude the counter item (order_number == 0).
    orders = [i for i in items if int(i["order_number"]) > 0]
    return sorted(orders, key=lambda x: int(x["order_number"]), reverse=True)


# ═══════════════════════════════════════════════════════════════════════════════
# Page handlers
# ═══════════════════════════════════════════════════════════════════════════════

def handle_home() -> dict:
    """
    Render the Home page.
    Mirrors index.php: hero images, About Us, Contact Us sections.
    Static image paths resolve through /images/* which this function handles.
    """
    body = _header("") + _nav("Home") + """
  <hr>
  <div id="mainContent">
    <div id="mainPictures" class="center">
      <table>
        <tr>
          <td><img src="/images/Coffee-and-Pastries.jpg" height=auto width="490"></td>
          <td><img src="/images/Cake-Vitrine.jpg" height=auto width="450"></td>
        </tr>
      </table>
      <hr>
      <p>Our caf&eacute; offers an assortment of delicious and delectable pastries and coffees
         that will put a smile on your face. From cookies to croissants, tarts and cakes,
         each treat is especially prepared to excite your tastebuds and brighten your day!</p>
      <br>
      <table>
        <tr>
          <td bgcolor="aquamarine">
            <div class="cursiveText">Frank bakes a rich variety of cookies. Try them all!</div>
            <table><tr><td><img src="/images/Cookies.jpg" height=auto width="300"></td></tr></table>
          </td>
          <td bgcolor="orange">
            <table>
              <tr>
                <td><img src="/images/Cup-of-Hot-Chocolate.jpg" height=auto width="200"></td>
                <td class="cursiveText">Tea,<br>Coffee,<br>Lattes,<br>and Hot Chocolate.<br>Yes, we have it!</td>
              </tr>
            </table>
          </td>
          <td bgcolor="aquamarine">
            <div class="cursiveText">Our tarts are always <br/> a customer favorite!<br><br></div>
            <table>
              <tr>
                <td><img src="/images/Strawberry-Tarts.jpg" height=auto width="170"></td>
                <td><img src="/images/Strawberry-Blueberry-Tarts.jpg" height=auto width="170"></td>
              </tr>
            </table>
          </td>
        </tr>
      </table>
      <hr>
    </div>
  </div>

  <div id="aboutUs" class="center">
    <hr>
    <div><h2>About Us</h2></div>
    <table>
      <tr>
        <td><img src="/images/Frank-Martha.jpg" height=auto width="400"></td>
        <td><p>Frank and Martha have been adding sweetness to their customers' lives since 2020.
               Frank&#39;s recipes have been passed down from his mother and use simple and fresh
               ingredients to produce delightful flavors. Both of them will personally greet you
               with a welcoming smile when you visit!</p></td>
      </tr>
    </table>
    <hr>
  </div>

  <div id="contactUs" align="center">
    <hr>
    <div><h2>Contact Us</h2></div>
    <table><tr><td><img src="/images/Coffee-Shop.jpg" height=auto width="120"></td></tr></table>
    <div><p>123 Any Street<br>Any Town, USA<br><br>Tel: +1-800-555-0193</p></div>
    <div><h3>Hours</h3></div>
    <div>Weekdays: 6:00am - 6:00pm<br>Saturday: 7:00am - 7:00pm<br>Closed on Sundays</div>
  </div>
""" + _footer()
    return _html_response(body)


def handle_menu() -> dict:
    """
    Render the Menu page.
    Reads all products from DynamoDB, groups them by product_group,
    and builds an order form identical in structure to the original menu.php.
    Prices come from DynamoDB, never from the submitted form.
    JavaScript updates the live order total as quantities change.
    """
    try:
        products = _get_all_products()
    except ClientError as e:
        logger.exception("DynamoDB error fetching products")
        return _error_response(f"Could not load menu: {e}", 500)

    # Group products: 1 = Pastries, 2 = Drinks
    GROUP_NAMES = {1: "Pastries", 2: "Drinks"}

    # Build the product cards, inserting a group header when the group changes.
    cards_html = []
    prev_group = None
    num_items  = len(products)

    for prod in products:
        gid = int(prod.get("product_group", 1))
        if gid != prev_group:
            # New group separator
            group_name = html.escape(GROUP_NAMES.get(gid, str(gid)))
            cards_html.append(f'<hr><div class="cursiveText"><p>{group_name}</p></div>')
            prev_group = gid

        pid         = int(prod["id"])
        name        = html.escape(str(prod["product_name"]))
        desc        = html.escape(str(prod["description"]))
        price_dec   = Decimal(str(prod["price"]))
        price_str   = f"{price_dec:.2f}"
        image_url   = html.escape(str(prod.get("image_url", "images/default-image.jpg")))
        # Rewrite relative image paths to absolute API paths
        if not image_url.startswith("/"):
            image_url = "/" + image_url

        cards_html.append(f"""
  <div class="column">
    <div class="card">
      <img src="{image_url}" style="width:100%">
      <div class="container">
        <h2 class="productTitle">{name}</h2>
        <p class="center">${price_str}</p>
        <p class="center">{desc}</p>
        <input type="hidden" name="productId[]"   value="{pid}">
        <input type="hidden" name="productName[]" value="{name}">
        <input type="hidden" name="price[]"       value="{price_str}">
        <div class="center">
          Quantity: <input name="quantity[]" type="number" min="0" max="15" value="0" maxlength="2"
                           onchange="updateTotal({pid}, this.value, {price_str})">
        </div>
        <br>
      </div>
    </div>
  </div>""")

    cards_html.append("""
  <div>
    <p class="center">Order Total: $<span id="orderTotal">0.00</span></p>
  </div>
  <br>
  <input type="Submit" value="Submit Order" class="button">
  <br><br>
  <input type="Reset"  value="Reset Order"  class="button" onclick="resetForm()">
""")

    # JavaScript for live total update (mirrors the original menu.php JS)
    js = f"""
<script>
  /* Initialize per-item total array – one slot per product */
  var itemTotals = new Array({num_items});
  for (var i = 0; i < itemTotals.length; i++) {{ itemTotals[i] = 0.00; }}

  /* Recalculate the basket total */
  function calculateOrderTotal() {{
    var t = 0.00;
    for (var i = 0; i < itemTotals.length; i++) {{ t += itemTotals[i]; }}
    return t;
  }}

  /* Reset all quantities and the displayed total */
  function resetForm() {{
    document.getElementById("orderForm").reset();
    document.getElementById("orderTotal").innerHTML = "0.00";
    for (var i = 0; i < itemTotals.length; i++) {{ itemTotals[i] = 0.00; }}
  }}

  /* Called by each quantity input's onchange – itemNo is the product id (1-based) */
  function updateTotal(itemNo, quantity, price) {{
    itemTotals[itemNo] = quantity * price;
    document.getElementById("orderTotal").innerHTML = calculateOrderTotal().toFixed(2);
  }}

  /* Reject submission if the basket is empty */
  function validateOrder() {{
    if (calculateOrderTotal() <= 0.0) {{
      alert('Please select at least one item to buy.');
      return false;
    }}
  }}
</script>
"""

    body = (
        _header("Menu")
        + _nav("Menu")
        + '\n<form id="orderForm" action="/order" method="post" onsubmit="return validateOrder()">\n'
        + "".join(cards_html)
        + "</form>\n"
        + js
        + _footer()
    )
    return _html_response(body)


def handle_order(event: dict) -> dict:
    """
    Process a POST /order request.
    1. Parse the form-encoded body to extract productId[] and quantity[].
    2. Look up each product's price from DynamoDB (never trusts submitted price).
    3. Compute line-item amounts and the order total.
    4. Atomically allocate the next order number via the counter item.
    5. Write the order (with embedded line items) to the orders table.
    6. Render the Order Confirmation page.
    """
    form = _parse_form_body(event)

    product_ids = form.get("productId[]", [])
    quantities  = form.get("quantity[]",  [])

    if not product_ids:
        return _error_response("No products submitted.", 400)

    # Pair up ids and quantities; ignore items with quantity == 0.
    order_items = []
    for pid_str, qty_str in zip(product_ids, quantities):
        try:
            qty = int(qty_str)
        except ValueError:
            qty = 0
        if qty <= 0:
            continue

        # Look up price from DynamoDB – this is the authoritative price.
        pid = int(pid_str)
        try:
            resp = prod_table.get_item(Key={"id": pid})
        except ClientError as e:
            logger.exception("DynamoDB GetItem failed for product %s", pid)
            return _error_response(f"Product lookup failed: {e}", 500)

        item = resp.get("Item")
        if not item:
            logger.warning("Product id %s not found in table", pid)
            continue

        price  = Decimal(str(item["price"]))
        name   = str(item["product_name"])
        amount = price * qty
        order_items.append({
            "product_id":   pid,
            "product_name": name,
            "price":        price,
            "quantity":     qty,
            "amount":       amount,
        })

    if not order_items:
        return _error_response("All submitted quantities were zero or invalid.", 400)

    # Sum the order total.
    total_amount = sum(oi["amount"] for oi in order_items)

    # Allocate a unique, sequential order number atomically.
    try:
        order_number = _next_order_number()
    except ClientError as e:
        logger.exception("Counter update failed")
        return _error_response(f"Could not allocate order number: {e}", 500)

    # Timestamp in UTC (matches the original app's behaviour).
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    # Build the DynamoDB item: order metadata + embedded line_items list.
    ddb_item = {
        "order_number":    order_number,
        "order_date_time": now_str,
        "amount":          total_amount,
        "line_items": [
            {
                "order_item_number": idx + 1,
                "product_id":        oi["product_id"],
                "product_name":      oi["product_name"],
                "price":             oi["price"],
                "quantity":          oi["quantity"],
                "amount":            oi["amount"],
            }
            for idx, oi in enumerate(order_items)
        ],
    }

    try:
        ord_table.put_item(Item=ddb_item)
    except ClientError as e:
        logger.exception("DynamoDB PutItem failed for order %s", order_number)
        return _error_response(f"Could not save order: {e}", 500)

    logger.info("Saved order %s, total $%.2f", order_number, total_amount)

    # ── Render confirmation page ─────────────────────────────────────────────
    date_part = now_str[:10]
    time_part = now_str[11:19]
    rows = ""
    for oi in order_items:
        # HTML-escape any stored text before embedding in the page.
        safe_name = html.escape(oi["product_name"])
        rows += f"""<tr>
  <td align="center">{safe_name}</td>
  <td align="center">${oi['price']:.2f}</td>
  <td align="center">{oi['quantity']}</td>
  <td align="center">${oi['amount']:.2f}</td>
</tr>"""

    body = _header("Order Confirmation") + _nav("") + f"""
  <hr>
  <div class="cursiveText"><p>Order Confirmation</p></div>
  <p class="center">Thank you for your order! It will be available for pickup within 15 minutes.
     Your order number and details are shown below.</p>
  <div>
    <p><b>Order Number: {order_number}&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Date: {date_part}
       &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Time: {time_part}
       &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Total Amount: ${total_amount:.2f}</b></p>
    <table style="width:80%">
      <tr><th>Item</th><th>Price</th><th>Quantity</th><th>Amount</th></tr>
      {rows}
    </table>
  </div>
  <br>
""" + _footer()
    return _html_response(body)


def handle_history() -> dict:
    """
    Render the Order History page.
    Scans the orders table, skips the counter item (order_number=0),
    and displays orders newest-first with their embedded line items.
    All text from DynamoDB is HTML-escaped before rendering.
    """
    try:
        orders = _get_all_orders()
    except ClientError as e:
        logger.exception("DynamoDB error fetching orders")
        return _error_response(f"Could not load order history: {e}", 500)

    sections = []

    if not orders:
        sections.append('<p class="center">You have no orders at this time.</p>')
    else:
        for order in orders:
            order_number = int(order["order_number"])
            dt           = str(order.get("order_date_time", ""))
            date_part    = dt[:10]
            time_part    = dt[11:19]
            total        = Decimal(str(order.get("amount", "0")))

            line_items = sorted(
                order.get("line_items", []),
                key=lambda x: int(x.get("order_item_number", 0)),
            )

            rows = ""
            for li in line_items:
                safe_name = html.escape(str(li.get("product_name", "")))
                price     = Decimal(str(li.get("price",    "0")))
                qty       = int(li.get("quantity", 0))
                amt       = Decimal(str(li.get("amount",   "0")))
                rows += f"""<tr>
  <td align="center">{safe_name}</td>
  <td align="center">${price:.2f}</td>
  <td align="center">{qty}</td>
  <td align="center">${amt:.2f}</td>
</tr>"""

            sections.append(f"""
<div>
  <p><b>Order Number: {order_number}&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Date: {date_part}
     &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Time: {time_part}
     &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Total Amount: ${total:.2f}</b></p>
  <table style="width:80%">
    <tr><th>Item</th><th>Price</th><th>Quantity</th><th>Amount</th></tr>
    {rows}
  </table>
</div>
<hr>""")

    body = (
        _header("Order History")
        + _nav("Order History")
        + """
  <hr>
  <div class="cursiveText"><p>Order History</p></div>
"""
        + "\n".join(sections)
        + "\n<br>\n"
        + _footer()
    )
    return _html_response(body)


def handle_static(path: str) -> dict:
    """
    Serve a static file (CSS or image) packaged inside the Lambda zip.
    The zip includes css/ and images/ directories relative to /var/task.

    CSS  files are returned as text/css.
    Images are returned base64-encoded with isBase64Encoded=True so that
    API Gateway reconstructs the binary response correctly.
    The path argument is the URL path, e.g. '/css/styles.css' or '/images/Coffee.jpg'.
    """
    # Strip leading slash; the file lives at /var/task/<path>
    rel = path.lstrip("/")
    file_path = BASE_DIR / rel

    if not file_path.exists():
        return _error_response(f"Static file not found: {rel}", 404)

    # Determine MIME type from the file extension.
    mime, _ = mimetypes.guess_type(str(file_path))
    if mime is None:
        mime = "application/octet-stream"

    suffix = file_path.suffix.lower()
    is_binary = suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".ico"}

    if is_binary:
        # Read as bytes and base64-encode for API Gateway.
        with open(file_path, "rb") as fh:
            encoded = base64.b64encode(fh.read()).decode("ascii")
        return {
            "statusCode":      200,
            "headers":         {"Content-Type": mime},
            "body":            encoded,
            "isBase64Encoded": True,
        }
    else:
        # Read as text (CSS).
        with open(file_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        return {
            "statusCode": 200,
            "headers":    {"Content-Type": mime},
            "body":       content,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# Lambda entry point
# ═══════════════════════════════════════════════════════════════════════════════

def lambda_handler(event, context):
    """
    Main entry point.  API Gateway HTTP API sends payload format 2.0 events.
    Key fields used:
      requestContext.http.method  – HTTP method (GET, POST, …)
      requestContext.http.path    – URL path (e.g. '/menu')
      body                        – request body (may be base64-encoded)
      isBase64Encoded             – whether body is base64

    Routes:
      GET  /           -> Home page
      GET  /menu       -> Menu page
      POST /order      -> Order processing + confirmation
      GET  /history    -> Order history
      GET  /css/**     -> Static CSS
      GET  /images/**  -> Static images (base64 binary)
    """
    logger.info("Event: %s", json.dumps(event, default=str))

    # Extract method and path from the payload-format-2.0 structure.
    http       = event.get("requestContext", {}).get("http", {})
    method     = http.get("method", "GET").upper()
    raw_path   = event.get("rawPath", "/")

    # Normalise: strip trailing slash unless it is just '/'.
    path = raw_path.rstrip("/") or "/"

    logger.info("Routing %s %s", method, path)

    # ── Static assets ────────────────────────────────────────────────────────
    if method == "GET" and (path.startswith("/css/") or path.startswith("/images/")):
        return handle_static(path)

    # ── Page routes ──────────────────────────────────────────────────────────
    if method == "GET" and path == "/":
        return handle_home()

    if method == "GET" and path == "/menu":
        return handle_menu()

    if method == "POST" and path == "/order":
        return handle_order(event)

    if method == "GET" and path == "/history":
        return handle_history()

    # ── 404 ──────────────────────────────────────────────────────────────────
    return _error_response(f"Not found: {method} {path}", 404)
