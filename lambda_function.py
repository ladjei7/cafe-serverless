"""
Serverless cafe app: one AWS Lambda function behind an Amazon API Gateway HTTP API,
storing data in Amazon DynamoDB.

This replaces the PHP/Apache/RDS (MySQL) version of the rclc/cafe-app. The pages and
behavior are the same: Home, Menu (order form), Order Confirmation, and Order History.

Routes (API Gateway HTTP API, payload format 2.0):
    GET  /               Home page
    GET  /menu           Menu and order form (reads the products table)
    POST /order          Order confirmation (writes the orders table)
    GET  /orders         Order history (reads the orders table)
    GET  /css/<file>     Style sheets packaged with the function
    GET  /images/<file>  Images packaged with the function

Environment variables (all optional, defaults shown):
    PRODUCTS_TABLE    cafe-products
    ORDERS_TABLE      cafe-orders
    CURRENCY          $
    TIME_ZONE         America/New_York
    SHOW_SERVER_INFO  false
"""

import base64
import html
import mimetypes
import os
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs

import boto3
from boto3.dynamodb.conditions import Attr

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

PRODUCTS_TABLE = os.environ.get("PRODUCTS_TABLE", "cafe-products")
ORDERS_TABLE = os.environ.get("ORDERS_TABLE", "cafe-orders")
CURRENCY = os.environ.get("CURRENCY", "$")
TIME_ZONE = os.environ.get("TIME_ZONE", "America/New_York")
SHOW_SERVER_INFO = os.environ.get("SHOW_SERVER_INFO", "false").lower() == "true"

MAX_QUANTITY = 15
STATIC_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

dynamodb = boto3.resource("dynamodb")


# --------------------------------------------------------------------------- helpers

def esc(value):
    """HTML-escape any value before it is placed in a page."""
    return html.escape(str(value), quote=True)


def money(value):
    return "{:,.2f}".format(Decimal(value))


def now_string():
    """Current local time as 'YYYY-MM-DD HH:MM:SS' in the configured time zone."""
    try:
        tz = ZoneInfo(TIME_ZONE)
    except Exception:
        tz = timezone.utc
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def response(status, body, content_type="text/html; charset=utf-8"):
    return {
        "statusCode": status,
        "headers": {"Content-Type": content_type, "Cache-Control": "no-store"},
        "body": body,
    }


def static_file(folder, name):
    """Serve a file packaged in the static folder (base64 so images survive API Gateway)."""
    safe = os.path.basename(name)
    path = os.path.join(STATIC_ROOT, folder, safe)
    if not safe or not os.path.isfile(path):
        return response(404, "Not found", "text/plain")
    content_type = mimetypes.guess_type(safe)[0] or "application/octet-stream"
    with open(path, "rb") as handle:
        data = handle.read()
    if content_type.startswith("text/"):
        return {
            "statusCode": 200,
            "headers": {"Content-Type": content_type, "Cache-Control": "public, max-age=3600"},
            "body": data.decode("utf-8"),
        }
    return {
        "statusCode": 200,
        "headers": {"Content-Type": content_type, "Cache-Control": "public, max-age=86400"},
        "isBase64Encoded": True,
        "body": base64.b64encode(data).decode("ascii"),
    }


# --------------------------------------------------------------------------- page layout

def server_info(context):
    if not SHOW_SERVER_INFO:
        return ""
    region = os.environ.get("AWS_REGION", "unknown")
    function = getattr(context, "function_name", "unknown")
    return (
        '<div class="center"><p><b>Served by AWS Lambda</b> function: %s &nbsp; Region: %s</p></div>'
        % (esc(function), esc(region))
    )


def page(title, body, context, active="", extra_css=""):
    def nav(name, href, label):
        cls = ' class="active"' if name == active else ""
        return '<a href="%s"%s>%s</a>' % (href, cls, label)

    return """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>%s</title>
<link rel="stylesheet" href="/css/styles.css">%s
</head>
<body class="bodyStyle">
	<div id="header" class="mainHeader">
		<hr>
		<div class="center">Caf&eacute;</div>
	</div>
	<br>
	%s
	<hr>
	<div class="topnav">
		%s
		%s
		%s
	</div>
	<hr>
%s
	<br>
	<div id="Copyright" class="center">
		<h5>&copy; 2020, Amazon Web Services, Inc. or its Affiliates. All rights reserved.</h5>
	</div>
</body>
</html>""" % (
        title,
        extra_css,
        server_info(context),
        nav("home", "/", "Home"),
        nav("menu", "/menu", "Menu"),
        nav("orders", "/orders", "Order History"),
        body,
    )


# --------------------------------------------------------------------------- pages

HOME_BODY = """	<div id="mainContent">
		<div id="mainPictures" class="center">
			<table>
				<tr>
					<td><img src="/images/Coffee-and-Pastries.jpg" height=auto width="490"></td>
					<td><img src="/images/Cake-Vitrine.jpg" height=auto width="450"></td>
				</tr>
			</table>
			<hr>
			<p>Our caf&eacute; offers an assortment of delicious and delectable pastries and coffees that will put a smile on your face. From cookies to croissants, tarts and cakes, each treat is especially prepared to excite your tastebuds and brighten your day!</p>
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
								<td class="cursiveText">Tea,<br>Coffee,<br>Lattes,<br> and Hot Chocolate.<br>Yes, we have it!</td>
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
				<td><p>Frank and Martha have been adding sweetness to their customers' lives since 2020.  Frank's recipes have been passed down from his mother and use simple and fresh ingredients to produce delightful flavors.  Both of them will personally greet you with a welcoming smile when you visit!</p></td>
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
	</div>"""


def get_all_products():
    """Scan the (small) products table and return items sorted by group, then id."""
    table = dynamodb.Table(PRODUCTS_TABLE)
    items = []
    kwargs = {}
    while True:
        result = table.scan(**kwargs)
        items.extend(result.get("Items", []))
        if "LastEvaluatedKey" not in result:
            break
        kwargs["ExclusiveStartKey"] = result["LastEvaluatedKey"]
    items.sort(key=lambda p: (int(p["product_group"]), int(p["id"])))
    return items


MENU_SCRIPT = """
<script>
	var itemTotals = {};
	function calculateOrderTotal() {
		var total = 0.0;
		for (var key in itemTotals) { total += itemTotals[key]; }
		return total;
	}
	function resetForm() {
		document.getElementById("orderForm").reset();
		document.getElementById("orderTotal").innerHTML = "0.00";
		itemTotals = {};
	}
	function updateTotal(itemNo, quantity, price) {
		itemTotals[itemNo] = quantity * price;
		document.getElementById("orderTotal").innerHTML = calculateOrderTotal().toFixed(2);
	}
	function validateOrder() {
		if (calculateOrderTotal() <= 0.0) {
			alert('Please select at least one item to buy.');
			return false;
		}
	}
	document.getElementById("orderTotal").innerHTML = "0.00";
</script>"""


def menu_page(context):
    products = get_all_products()
    if not products:
        body = '<br><p class="center">There are no items on the menu.</p>'
        return response(200, page("Caf&eacute; Menu", body, context, "menu",
                                  '\n<link rel="stylesheet" href="/css/menu.css">'))

    parts = ['<form id="orderForm" action="/order" method="post" onsubmit="return validateOrder()">']
    previous_group = None
    for product in products:
        if product["product_group"] != previous_group:
            parts.append('<hr><div class="cursiveText"><p>%s</p></div>' % esc(product["group_name"]))
            previous_group = product["product_group"]
        price = money(product["price"])
        pid = int(product["id"])
        parts.append(
            '<div class="column"><div class="card">'
            '<img src="/%s" style="width: 100%%">'
            '<div class="container">'
            '<h2 class="productTitle">%s</h2>'
            '<p class="center">%s%s</p>'
            '<p class="center">%s</p>'
            '<input type="hidden" name="productId" value="%d">'
            '<div class="center">Quantity: <input name="quantity" type="number" min="0" max="%d" value="0" '
            'onchange="updateTotal(%d, this.value, %s)"></div><br>'
            '</div></div></div>'
            % (esc(product.get("image_url", "images/default-image.jpg")), esc(product["product_name"]),
               esc(CURRENCY), price, esc(product["description"]), pid, MAX_QUANTITY, pid, price.replace(",", ""))
        )
    parts.append('<div><p class="center">Order Total: %s<span id="orderTotal"></span></p></div>' % esc(CURRENCY))
    parts.append('<br> <input type="Submit" value="Submit Order" class="button">')
    parts.append('<br> <br> <input type="Reset" value="Reset Order" class="button" onclick="resetForm()">')
    parts.append("</form>")
    body = "\n".join(parts) + MENU_SCRIPT
    return response(200, page("Caf&eacute; Menu", body, context, "menu",
                              '\n<link rel="stylesheet" href="/css/menu.css">'))


def read_form(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return parse_qs(raw, keep_blank_values=True)


def next_order_number():
    """Atomic counter kept in the orders table as item order_number = 0."""
    table = dynamodb.Table(ORDERS_TABLE)
    result = table.update_item(
        Key={"order_number": 0},
        UpdateExpression="ADD last_number :one",
        ExpressionAttributeValues={":one": 1},
        ReturnValues="UPDATED_NEW",
    )
    return int(result["Attributes"]["last_number"])


def order_table_html(order):
    rows = ['<table style="width: 80%"><tr><th>Item</th><th>Price</th><th>Quantity</th><th>Amount</th></tr>']
    for item in order["items"]:
        rows.append(
            '<tr><td align="center">%s</td><td align="center">%s%s</td>'
            '<td align="center">%d</td><td align="center">%s%s</td></tr>'
            % (esc(item["product_name"]), esc(CURRENCY), money(item["price"]),
               int(item["quantity"]), esc(CURRENCY), money(item["amount"]))
        )
    rows.append("</table>")
    return "".join(rows)


def order_header_html(order):
    stamp = str(order["order_date_time"])
    return (
        "<p><b>Order Number: %d&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Date: %s&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"
        "Time: %s&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Total Amount: %s%s</b></p>"
        % (int(order["order_number"]), esc(stamp[:10]), esc(stamp[11:19]),
           esc(CURRENCY), money(order["amount"]))
    )


def process_order(event, context):
    form = read_form(event)
    product_ids = form.get("productId", [])
    quantities = form.get("quantity", [])

    products = dynamodb.Table(PRODUCTS_TABLE)
    items = []
    total = Decimal("0")
    for pid, qty in zip(product_ids, quantities):
        try:
            pid_n, qty_n = int(pid), int(qty)
        except ValueError:
            continue
        if qty_n <= 0 or qty_n > MAX_QUANTITY:
            continue
        # Price comes from the table, never from the submitted form.
        product = products.get_item(Key={"id": pid_n}).get("Item")
        if not product:
            continue
        amount = Decimal(product["price"]) * qty_n
        total += amount
        items.append({
            "item_number": len(items) + 1,
            "product_id": pid_n,
            "product_name": product["product_name"],
            "price": Decimal(product["price"]),
            "quantity": qty_n,
            "amount": amount,
        })

    if not items:
        body = '<p class="center">Please select at least one item to buy. <a href="/menu">Back to the menu</a></p>'
        return response(400, page("Caf&eacute; Order", body, context, "menu"))

    order = {
        "order_number": next_order_number(),
        "order_date_time": now_string(),
        "amount": total,
        "items": items,
    }
    dynamodb.Table(ORDERS_TABLE).put_item(Item=order)

    body = (
        '<div class="cursiveText"><p>Order Confirmation</p></div>'
        '<p class="center">Thank for your order! It will be available for pickup within 15 minutes. '
        "Your order number and details are shown below.</p>"
        "<div>" + order_header_html(order) + order_table_html(order) + "</div>"
    )
    return response(200, page("Caf&eacute; Order Confirmation", body, context, "menu"))


def orders_page(context):
    table = dynamodb.Table(ORDERS_TABLE)
    orders = []
    kwargs = {"FilterExpression": Attr("order_number").gt(0)}
    while True:
        result = table.scan(**kwargs)
        orders.extend(result.get("Items", []))
        if "LastEvaluatedKey" not in result:
            break
        kwargs["ExclusiveStartKey"] = result["LastEvaluatedKey"]
    orders.sort(key=lambda o: int(o["order_number"]), reverse=True)

    if not orders:
        inner = '<p class="center">You have no orders at this time.</p>'
    else:
        inner = "".join(
            "<div>" + order_header_html(o) + order_table_html(o) + "</div><hr>" for o in orders
        )
    body = '<div class="cursiveText"><p>Order History</p></div>' + inner
    return response(200, page("Caf&eacute; Order History", body, context, "orders"))


# --------------------------------------------------------------------------- entry point

def lambda_handler(event, context):
    http = event.get("requestContext", {}).get("http", {})
    method = http.get("method", "GET").upper()
    path = event.get("rawPath", "/") or "/"
    if len(path) > 1:
        path = path.rstrip("/")

    try:
        if method == "GET" and path in ("/", "/index", "/index.php", "/cafe", "/cafe/index.php"):
            return response(200, page("Caf&eacute;!", HOME_BODY, context, "home"))
        if method == "GET" and path in ("/menu", "/menu.php", "/cafe/menu.php"):
            return menu_page(context)
        if method == "POST" and path in ("/order", "/processOrder.php", "/cafe/processOrder.php"):
            return process_order(event, context)
        if method == "GET" and path in ("/orders", "/orderHistory.php", "/cafe/orderHistory.php"):
            return orders_page(context)
        if method == "GET" and path.startswith("/css/"):
            return static_file("css", path[len("/css/"):])
        if method == "GET" and path.startswith("/images/"):
            return static_file("images", path[len("/images/"):])
        return response(404, "Not found", "text/plain")
    except Exception as error:  # log the detail, show a generic message
        print("ERROR: %r" % (error,))
        return response(500, "Something went wrong. Please try again.", "text/plain")
