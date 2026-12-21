# the transfer is accepted (status only)
POST {{base}}/transfers
X-Owner: a
{"from": "a", "to": "b", "amount": "30"}
HTTP 201
