# the transfer moves the amount (read back)
POST {{base}}/transfers
{"from": "a", "to": "b", "amount": "30"}
HTTP 201

GET {{base}}/accounts/a
HTTP 200
[Asserts]
jsonpath "$.balance" == "70"

GET {{base}}/accounts/b
HTTP 200
[Asserts]
jsonpath "$.balance" == "30"
