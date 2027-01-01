package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;

import java.math.BigDecimal;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.StreamSupport;

/**
 * Which values a tag of a data type keeps as they are written. The platform makes something of nearly every one, and
 * answers Good: 1 is false for a tag whose document names Boolean and true for a UDT instance's member, "yes" is a
 * Float8's 1.0, and 5 is a list of 64 bits. Whole numbers have their ranges in {@link TagRouteHandler}.
 */
final class ValueTypes {

    private static final Set<String> SCALARS = Set.of("boolean", "int1", "int2", "int4", "int8", "float4", "float8", "datetime",
        "string", "text");

    private ValueTypes() {
    }

    /** What is wrong with this value for a tag whose document names this type, or {@code null}. */
    static String problem(String typeName, JsonElement value) {
        return problem(typeName, value, false);
    }

    /**
     * What is wrong with this value for this type, or {@code null}: the platform would store another one, or none, and
     * say nothing. A binding is not judged. The platform has two readings. {@code isBrought}: that of a write and of a
     * value with no type named beside it, such as an instance's own for a member. It takes "yes" for true and "[1, 2]" for
     * a list; the other one, of a document that names the type, takes [5] for 5.
     */
    static String problem(String typeName, JsonElement value, boolean isBrought) {
        String type = typeName.toLowerCase(Locale.ROOT);
        if (value == null || value.isJsonNull() || value instanceof JsonObject object && object.has("bindType")) {
            return null;
        }
        if (type.endsWith("array")) {
            return listProblem(type.substring(0, type.length() - "array".length()), value, isBrought);
        }
        if ("dataset".equals(type)) {
            JsonElement table = value instanceof JsonPrimitive text && text.isString() ? NewTags.parsed(text.getAsString()) : value;
            return table instanceof JsonObject object && object.has("columns") || isBrought && isText(value, "") ? null
                : TagRouteHandler.brief(value) + " is not a table, and only those are kept here";
        }
        if (!SCALARS.contains(type) || isBrought && !(value instanceof JsonPrimitive) && ("string".equals(type) || "text".equals(type))) {
            // A text takes in any list or document, as its text.
            return null;
        }
        if (!isBrought && value instanceof JsonArray list && list.size() == 1) {
            return problem(type, list.get(0), false);
        }
        if (!(value instanceof JsonPrimitive one)) {
            return TagRouteHandler.brief(value) + " is not one value, and only that is kept here";
        }
        String plus = isBrought ? plusProblem(type, one) : null;
        if (plus != null) {
            return plus;
        }
        String wrong = switch (type) {
            case "boolean" -> isBoolean(one, isBrought) ? null : " is neither true nor false, and only those are kept here";
            case "float4", "float8" -> one.isString() && (isBrought ? number(one.getAsString()) == null && !"NaN".equals(one.getAsString())
                : !isNumber(one.getAsString())) ? " is not a number, and only those are kept here" : null;
            case "datetime" -> isDate(one) ? null : " is not a date that the gateway reads";
            default -> null;
        };
        return wrong != null ? TagRouteHandler.brief(one) + wrong : type.startsWith("int") ? TagRouteHandler.wholeProblem(type, one) : null;
    }

    private static String listProblem(String each, JsonElement value, boolean isBrought) {
        if (isBrought && isText(value, "[]")) {
            return "\"[]\" is read as a list of one empty value here: an empty text is the empty list";
        }
        if (isBrought && "boolean".equals(each) && value instanceof JsonPrimitive one && one.isBoolean()) {
            return null;
        }
        JsonElement list = isBrought ? listIn(value, "string".equals(each)) : value;
        return !(list instanceof JsonArray items) ? TagRouteHandler.brief(value) + (!(value instanceof JsonPrimitive text) || !text.isString() ? " is not a list, and only those are kept here"
                : " is text, and only a list is kept here" + (isBrought || !text.getAsString().strip().startsWith("[") ? "" : ": on the JSON tab, take the quotes around it out"))
            : StreamSupport.stream(items.spliterator(), false).map(one -> problem(each, one, isBrought)).filter(Objects::nonNull)
                .findFirst().orElse(null);
    }

    private static boolean isText(JsonElement value, String said) {
        return value instanceof JsonPrimitive text && text.isString() && text.getAsString().strip().equals(said);
    }

    /** The list that the platform reads out of a text, "[1, 2]": a comma and a space are between two values. Else the value. */
    static JsonElement listIn(JsonElement value, boolean ofText) {
        String all = value instanceof JsonPrimitive text && text.isString() ? text.getAsString().strip() : null;
        if (all == null || !all.isEmpty() && !all.startsWith("[") && (!ofText || NewTags.parsed(all) instanceof JsonObject)) {
            return value;
        }
        JsonArray out = new JsonArray();
        if (!all.isEmpty() && !all.startsWith("[")) {
            out.add(value);
        } else if (!all.isEmpty()) {
            List.of(all.replaceFirst("^\\[", "").replaceFirst("]$", "").split(", ")).forEach(out::add);
        }
        return out;
    }

    /**
     * What is wrong with "+5", or "1e3", where the document does not name the type: the platform then stores no value, or 1.
     * {@code null} when nothing is, or when the type is not a number.
     */
    static String plusProblem(String typeName, JsonElement value) {
        String type = typeName.toLowerCase(Locale.ROOT);
        JsonPrimitive plus = type.startsWith("int") || type.startsWith("float") ? plus(value) : null;
        return plus == null ? null : plus.getAsString().startsWith("+")
            ? plus + " starts with a plus sign, which the gateway does not read here: leave it out"
            : plus + " has an exponent, which the gateway does not read here: write the number out";
    }

    /** It does read 1E3, with a capital and no sign. */
    private static final Pattern EXPONENT = Pattern.compile("-?[0-9.,]+(e[-+]?|E\\+)[0-9]+\\s*");

    /** The first text in it that is a number with a plus sign in front or an exponent, or {@code null}. */
    static JsonPrimitive plus(JsonElement value) {
        if (value instanceof JsonArray array) {
            return StreamSupport.stream(array.spliterator(), false).map(ValueTypes::plus).filter(Objects::nonNull).findFirst().orElse(null);
        }
        return value instanceof JsonPrimitive text && text.isString()
            && (text.getAsString().startsWith("+") || EXPONENT.matcher(text.getAsString()).matches()) ? text : null;
    }

    /** The value for a tag that names this type, with 0 and 1 as false and true where the platform would take both for false. */
    static JsonElement asKept(String type, JsonElement value) {
        if (!type.toLowerCase(Locale.ROOT).startsWith("boolean")) {
            return value;
        }
        if (value instanceof JsonArray list) {
            JsonArray out = new JsonArray();
            list.forEach(each -> out.add(asKept("boolean", each)));
            return out.equals(list) ? value : out;
        }
        Boolean is = value instanceof JsonPrimitive one && !one.isBoolean() ? asBoolean(one) : null;
        return is == null ? value : new JsonPrimitive(is);
    }

    /** Whether the stored value is the sent one in the form that its type has: true for 1, a date's milliseconds for its text. */
    static boolean isConverted(JsonElement sent, JsonElement kept) {
        if (!(sent instanceof JsonPrimitive mine) || !(kept instanceof JsonPrimitive theirs)) {
            return false;
        }
        if (theirs.isBoolean() || mine.isBoolean()) {
            Boolean is = asBroughtBoolean(mine);
            return is != null && is.equals(asBoolean(theirs));
        }
        if (mine.isNumber() && theirs.isString() && isNumber(theirs.getAsString())) {
            // A text has 1e21 as "1.0E21".
            return !ExactNumbers.isOther(theirs, mine);
        }
        if (!theirs.isNumber() || !mine.isString()) {
            return false;
        }
        if (isNumber(mine.getAsString())) {
            return !ExactNumbers.isOther(mine, theirs);
        }
        Long date = asDate(mine.getAsString());
        return date != null && date == theirs.getAsBigDecimal().longValue();
    }

    static Boolean asBoolean(JsonPrimitive value) {
        if (!value.isBoolean() && value.getAsString().matches("[01](\\.0+)?")) {
            BigDecimal number = value.getAsBigDecimal();
            return number.signum() == 0 ? Boolean.FALSE : number.compareTo(BigDecimal.ONE) == 0 ? Boolean.TRUE : null;
        }
        return switch (value.getAsString().toLowerCase(Locale.ROOT)) {
            case "true" -> Boolean.TRUE;
            case "false" -> Boolean.FALSE;
            default -> null;
        };
    }

    private static final Set<String> TRUE = Set.of("true", "yes", "on", "y", "t");
    private static final Set<String> FALSE = Set.of("false", "no", "off", "n", "f");

    /** Whether the platform reads it as the one of the two that it says. Beside the type's name, what it does not know is false. */
    private static boolean isBoolean(JsonPrimitive value, boolean isBrought) {
        Boolean is = asBoolean(value) != null ? asBoolean(value) : asBroughtBoolean(value);
        return is != null && (isBrought || !is || asBoolean(value) != null);
    }

    /** As the platform reads it where the type is not named; {@code null} for 0.5, which is false as a number and 0.1 as text, and for other text. */
    private static Boolean asBroughtBoolean(JsonPrimitive value) {
        String text = value.getAsString().strip().toLowerCase(Locale.ROOT);
        if (value.isBoolean() || TRUE.contains(text) || FALSE.contains(text)) {
            return TRUE.contains(text);
        }
        BigDecimal number = value.isNumber() ? value.getAsBigDecimal() : text.startsWith("+") ? null : number(value.getAsString().strip());
        return number == null || number.signum() != 0 && number.abs().compareTo(BigDecimal.ONE) < 0 ? null
            : (Boolean) (number.signum() != 0);
    }

    private static boolean isDate(JsonPrimitive value) {
        return !value.isBoolean() && (value.isNumber() || asDate(value.getAsString()) != null);
    }

    /** Whether the tag's value is its own; an expression's or an OPC tag's is what the platform left there. */
    static boolean usesValue(JsonObject config) {
        return !(config.get("valueSource") instanceof JsonPrimitive source) || "memory".equalsIgnoreCase(source.getAsString());
    }

    /** The same for a tag that is there, which may have its source from a UDT definition. */
    static boolean usesValue(TagProvider provider, TagPath path, JsonObject sent, JsonObject stored) {
        if (stored.has("valueSource") || sent.has("valueSource")) {
            return usesValue(stored.has("valueSource") ? stored : sent);
        }
        String source = Readings.property(provider, path, "ValueSource");
        return source == null || "memory".equalsIgnoreCase(source);
    }

    private static final BigDecimal A_DATE = BigDecimal.valueOf(100_000_000_000L);

    /** Whether two dates in milliseconds, since 1973, are less than one apart: the platform keeps no part of one. */
    static boolean isSameMoment(JsonElement sent, JsonElement kept) {
        return sent instanceof JsonPrimitive mine && kept instanceof JsonPrimitive theirs && mine.isNumber() && theirs.isNumber()
            && theirs.getAsBigDecimal().compareTo(A_DATE) > 0 && mine.getAsBigDecimal().subtract(theirs.getAsBigDecimal()).abs().compareTo(BigDecimal.ONE) < 0;
    }

    /** As the platform's own parser reads it. */
    static Long asDate(String text) {
        if (text.isBlank()) {
            return null;
        }
        JsonObject tag = new JsonObject();
        tag.addProperty("name", "date");
        tag.addProperty("tagType", "AtomicTag");
        tag.addProperty("dataType", "DateTime");
        tag.addProperty("value", text);
        JsonElement read = TagRouteHandler.asRead(tag).get("value");
        return read instanceof JsonPrimitive date && date.isNumber() ? date.getAsLong() : null;
    }

    static boolean isNumber(String text) {
        try {
            asNumber(text);
            return true;
        } catch (NumberFormatException e) {
            return Set.of("NaN", "Infinity", "-Infinity").contains(text);
        }
    }

    /** The number that the platform reads in this text; what it reads as another one is none here. */
    static BigDecimal asNumber(String text) {
        BigDecimal number = number(text);
        return number != null ? number : new BigDecimal(text.strip());
    }

    /**
     * The forms that it is sure to read as they say: 5, -5.0, 1,234.5, 1E3, 5d, and a space behind. It reads "1e3" as 1, "1,23"
     * as 123, "12%" as 12, and "0x10" and "" as 0.
     */
    private static final Pattern NUMBER = Pattern.compile(
        "(\\+?[0-9]+(?:\\.[0-9]*)?|-?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+|(?=\\.[0-9]))(?:\\.[0-9]*)?(?:E-?[0-9]{1,9})?)\\s*[dDfFlL]?\\s*");

    /** {@code null} for any other text. */
    static BigDecimal number(String text) {
        Matcher number = NUMBER.matcher(text);
        return number.matches() ? new BigDecimal(number.group(1).replace(",", "")) : null;
    }
}
