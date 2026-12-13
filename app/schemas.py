from marshmallow import Schema, ValidationError, fields, validate, validates_schema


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


class CategorySchema(Schema):
    id = fields.Int(dump_only=True)
    name = fields.Str(
        required=True,
        validate=validate.Length(min=1, max=100),
    )
    # allow_none=True дозволяє створювати глобальні категорії (user_id = null або не передано)
    user_id = fields.Int(load_default=None, allow_none=True)


class CategoryQuerySchema(Schema):
    user_id = fields.Int(required=False)


class RecordSchema(Schema):
    id = fields.Int(dump_only=True)
    user_id = fields.Int(required=True)
    category_id = fields.Int(required=True)
    amount = fields.Float(
        required=True,
        validate=validate.Range(min=0.01, error="Amount must be a positive number"),
    )
    created_at = fields.DateTime(dump_only=True)


class RecordFilterQuerySchema(Schema):
    user_id = fields.Int(required=False)
    category_id = fields.Int(required=False)

    @validates_schema
    def validate_at_least_one_filter(self, data, **kwargs):
        if not data.get("user_id") and not data.get("category_id"):
            raise ValidationError(
                "At least one query parameter ('user_id' or 'category_id') is required"
            )