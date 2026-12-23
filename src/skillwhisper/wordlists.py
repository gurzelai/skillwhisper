"""Words the prompt hint must not trust, in English and Spanish, without accents."""

STOPWORDS = frozenset(  # ignored everywhere
    """
    the and for with that this from have has are was you your can could would should about
    into what when where which how not but all any need want make use using please help let
    get just like some more than then them they will also que los las una uno unos unas con
    por para como pero mas del esta este esto esos esas cual cuando donde quiero necesito
    hacer puedes puedo tengo tiene sobre entre ayuda ayudar ayudame
    """.split()  # noqa: SIM905
)
ACTION_WORDS = frozenset(  # English verbs that start skill names (find-grants, run-tests)
    """
    analyze audit build check create find fix generate get make parse review run search send
    summarize update validate write
    """.split()  # noqa: SIM905
)
GENERIC_NAME_WORDS = frozenset(  # too common in everyday prompts to identify a skill
    """
    nueva nuevo nuevas nuevos cuenta cuentas informe informes resumen resumenes datos tema
    new account accounts report reports summary tool tools helper
    """.split()  # noqa: SIM905
)
# Words that show up in any description, prompt, log or code review whatever the topic is:
# they never count as a description match.
EVERYDAY_WORDS = frozenset(
    """
    add again another ask back bad based best better big build change check code create data day
    different does done each easy end error every everything example few file find first folder
    full get give good handle handling happen happened here important include information instead
    kind know last later less list long look made mention minute month name need new next night
    nothing now number off old one only open order other out over own part people person place
    plan project put query question read real right run same say see send service set several
    short show since skill small someone something start still stop take tell test text thing
    three through time today together too turn two type understand until update use used user
    version want way week well whole why without word work write year yes yesterday

    abre abrir ahi ahora algo alguien algun alguna alli antes anade anadir aqui asi aun aunque
    ayer bien bueno buena busca buscar buscame busqueda cada cambia cambiar cambio carpeta casa
    caso casi cierra claro cosa crea crear cuatro cuenta dame datos decir deja dejar dentro desde
    despues dia dice diga dime dos durante ejemplo ella ellos empezar entonces entrada escribe
    estan estar fecha final forma fuera gente gusta haber habla hablar hable hace haga hago hasta
    hay haya haz hazlo hazme hecho hizo hora hoy igual importante informacion ir lado lanza largo
    leer lista llega llegar lleva llevar luego lugar manana manera mano mayor mejor mejorar menos
    mensaje mes mira mirar mismo misma momento mucho mucha muy nada nadie necesita ninguno noche
    nombre nota nuevo nueva numero nunca opcion orden otra otro pagina pagar palabra parte pasa
    pasado pasar pedir pequeno persona pide poco poder pone poner porque precio pregunta primer
    primera primero problema proyecto prueba puede pueda puesta quien quiera quiere repite
    respuesta revisa revisar saber sacar salir seguir segun segunda segundo semana ser sera
    sesion si sido siempre sigue sin solo son sus tambien tan tanto tarde tema tener tercera
    texto tiempo tipo toda todo tres tus usa usala usar uso usuario van varios varias vaya ver
    verdad verifica vez veces vida
    """.split()  # noqa: SIM905
)
