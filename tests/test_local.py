"""Local test of lambda_function.py against a mocked DynamoDB (moto). Run: python tests/test_local.py"""
import base64, json, os, sys
os.environ.update(AWS_DEFAULT_REGION="us-east-1", AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="x")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from moto import mock_aws
import boto3

class Ctx: function_name = "cafe-app"

def ev(method, path, body=None):
    e = {"requestContext": {"http": {"method": method}}, "rawPath": path}
    if body is not None:
        e["body"] = body
    return e

with mock_aws():
    ddb = boto3.client("dynamodb")
    ddb.create_table(TableName="cafe-products", KeySchema=[{"AttributeName":"id","KeyType":"HASH"}],
        AttributeDefinitions=[{"AttributeName":"id","AttributeType":"N"}], BillingMode="PAY_PER_REQUEST")
    ddb.create_table(TableName="cafe-orders", KeySchema=[{"AttributeName":"order_number","KeyType":"HASH"}],
        AttributeDefinitions=[{"AttributeName":"order_number","AttributeType":"N"}], BillingMode="PAY_PER_REQUEST")
    seed = json.load(open(os.path.join(os.path.dirname(__file__), "..", "products-seed.json")))
    ddb.batch_write_item(RequestItems=seed)
    import lambda_function as lf

    r = lf.lambda_handler(ev("GET", "/"), Ctx()); assert r["statusCode"] == 200 and "Caf" in r["body"]
    r = lf.lambda_handler(ev("GET", "/menu"), Ctx()); assert r["statusCode"] == 200
    assert r["body"].count('name="productId"') == 9 and "Croissant" in r["body"] and "$1.50" in r["body"], "menu"
    r = lf.lambda_handler(ev("GET", "/orders"), Ctx()); assert "no orders" in r["body"]
    # order: 2 donuts + 1 latte, with a tampered price field that must be ignored
    form = "productId=2&quantity=2&productId=9&quantity=1&productId=1&quantity=0&price=0.01"
    r = lf.lambda_handler(ev("POST", "/order", form), Ctx())
    assert r["statusCode"] == 200 and "Order Number: 1" in r["body"] and "Total Amount: $5.50" in r["body"], r["body"][-900:]
    r = lf.lambda_handler(ev("POST", "/order", "productId=1&quantity=1"), Ctx())
    assert "Order Number: 2" in r["body"] and "$1.50" in r["body"]
    # base64 body path
    b = base64.b64encode(b"productId=3&quantity=4").decode()
    e = ev("POST", "/order", b); e["isBase64Encoded"] = True
    r = lf.lambda_handler(e, Ctx()); assert "Order Number: 3" in r["body"] and "$10.00" in r["body"]
    # empty / invalid orders rejected
    r = lf.lambda_handler(ev("POST", "/order", "productId=1&quantity=0"), Ctx()); assert r["statusCode"] == 400
    r = lf.lambda_handler(ev("POST", "/order", "productId=1&quantity=99"), Ctx()); assert r["statusCode"] == 400
    r = lf.lambda_handler(ev("POST", "/order", "productId=abc&quantity=1"), Ctx()); assert r["statusCode"] == 400
    # history: newest first, counter item hidden
    r = lf.lambda_handler(ev("GET", "/orders"), Ctx()); body = r["body"]
    assert body.index("Order Number: 3") < body.index("Order Number: 2") < body.index("Order Number: 1")
    assert "Order Number: 0" not in body and "Donut" in body
    # static files
    r = lf.lambda_handler(ev("GET", "/css/styles.css"), Ctx()); assert r["statusCode"] == 200 and "text/css" in r["headers"]["Content-Type"]
    r = lf.lambda_handler(ev("GET", "/images/Latte.jpg"), Ctx())
    assert r["isBase64Encoded"] and base64.b64decode(r["body"])[:2] == b"\xff\xd8"
    assert lf.lambda_handler(ev("GET", "/images/../lambda_function.py"), Ctx())["statusCode"] == 404
    assert lf.lambda_handler(ev("GET", "/nope"), Ctx())["statusCode"] == 404
    # HTML escaping of stored text
    ddb.put_item(TableName="cafe-products", Item={"id":{"N":"10"},"product_name":{"S":"<script>x</script>"},"description":{"S":"d"},
        "price":{"N":"1.00"},"product_group":{"N":"2"},"group_name":{"S":"Drinks"},"image_url":{"S":"images/Latte.jpg"}})
    assert "<script>x</script>" not in lf.lambda_handler(ev("GET", "/menu"), Ctx())["body"]
    print("ALL TESTS PASSED")
