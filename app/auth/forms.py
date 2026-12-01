from flask_wtf import FlaskForm
from wtforms import EmailField, PasswordField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Email, Length

from config import ANGOLA_PROVINCES


class RegisterForm(FlaskForm):
    full_name = StringField("Nome completo", validators=[DataRequired(), Length(min=3, max=120)])
    email = EmailField("E-mail", validators=[DataRequired(), Email(), Length(max=150)])
    phone = StringField("Telefone (+244)", validators=[DataRequired(), Length(min=9, max=32)])
    location_province = SelectField(
        "Província",
        choices=[(p, p) for p in ANGOLA_PROVINCES],
        default="Luanda",
    )
    location_municipality = StringField("Município", validators=[DataRequired(), Length(min=2, max=64)])
    account_type = SelectField(
        "Tipo de Conta",
        choices=[
            ("buyer", "Tipo 1 — Comprador"),
            ("seller", "Tipo 2 — Vendedor (Requer verificação BI/NIF)"),
        ],
        default="buyer",
    )
    password = PasswordField("Palavra-passe", validators=[DataRequired(), Length(min=8, max=128)])
    submit = SubmitField("Criar Conta")


class LoginForm(FlaskForm):
    email = EmailField("E-mail", validators=[DataRequired(), Email()])
    password = PasswordField("Palavra-passe", validators=[DataRequired()])
    totp_code = StringField("Código 2FA (se ativo)", validators=[Length(max=10)])
    submit = SubmitField("Entrar")


class RecoverRequestForm(FlaskForm):
    email = EmailField("E-mail da conta", validators=[DataRequired(), Email()])
    submit = SubmitField("Pedir Código")


class RecoverConfirmForm(FlaskForm):
    email = EmailField("E-mail", validators=[DataRequired(), Email()])
    code = StringField("Código de recuperação", validators=[DataRequired(), Length(min=4, max=32)])
    new_password = PasswordField("Nova palavra-passe", validators=[DataRequired(), Length(min=8, max=128)])
    submit = SubmitField("Redefinir Palavra-passe")
