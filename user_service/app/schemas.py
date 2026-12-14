from marshmallow import Schema, fields, validate


class UserSchema(Schema):
    id = fields.Int(dump_only=True)
    name = fields.Str(
        required=True,
        validate=validate.Length(min=1, max=100),
    )
    password = fields.Str(
        required=True,
        load_only=True,
        validate=validate.Length(min=6, max=128),
    )
    role = fields.Str(dump_only=True)

class LoginSchema(Schema):
    name = fields.Str(required=True, validate=validate.Length(min=1, max=100))
    password = fields.Str(required=True, load_only=True)


class UserRoleUpdateSchema(Schema):
    role = fields.Str(
        required=True,
        validate=validate.OneOf(["user", "auditor", "admin"]),
    )