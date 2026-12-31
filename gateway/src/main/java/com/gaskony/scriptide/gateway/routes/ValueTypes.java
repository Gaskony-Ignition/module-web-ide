package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

import java.math.BigDecimal;
import java.util.Locale;
import java.util.Objects;
import java.util.Set;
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

    /** What is wrong with this value for this type, or {@code null}. A binding is not judged. */
    static String problem(String typeName, JsonElement value) {
        String type = typeName.toLowerCase(Locale.ROOT);
        if (value == null || value.isJsonNull() || value instanceof JsonObject object && object.has("bindType")) {
            return null;
        }
        if (type.endsWith("array")) {
            String each = type.substring(0, type.length() - "array".length());
            if (value instanceof JsonArray list) {
                return StreamSupport.stream(list.spliterator(), false).map(one -> problem(each, one)).filter(Objects::nonNull)
                    .findFirst().orElse(null);
            }
            return TagRouteHandler.brief(value) + " is not a list, and only those are kept here";
        }
        if ("dataset".equals(type)) {
            JsonElement table = value instanceof JsonPrimitive text && text.isString() ? NewTags.parsed(text.getAsString()) : value;
            return table instanceof JsonObject object && object.has("columns") ? null
                : TagRouteHandler.brief(value) + " is not a table, and only those are kept here";
        }
        if (!SCALARS.contains(type)) {
            return null;
        }
        if (!(value instanceof JsonPrimitive one)) {
            return TagRouteHandler.brief(value) + " is not one value, and only that is kept here";
        }
        String wrong = switch (type) {
            case "boolean" -> asBoolean(one) == null ? " is neither true nor false, and only those are kept here" : null;
            case "float4", "float8" -> one.isString() && !isNumber(one.getAsString()) ? " is not a number, and only those are kept here" : null;
            case "datetime" -> isDate(one) ? null : " is not a date that the gateway reads";
            default -> null;
        };
        return wrong == null ? null : TagRouteHandler.brief(one) + wrong;
    }

    /** The value for a tag that names this type, with 0 and 1 as false and true where the platform would take both for false. */
    static JsonElement asKept(String type, JsonElement value) {
        if (!type.toLowerCase(Locale.ROOT).startsWith("boolean")) {
            return value;
        }
        if (value instanceof JsonArray list && type.length() > "boolean".length()) {
            JsonArray out = new JsonArray();
            list.forEach(each -> out.add(asKept("boolean", each)));
            return out.equals(list) ? value : out;
        }
        Boolean is = value instanceof JsonPrimitive one && !one.isBoolean() ? asBoolean(one) : null;
        return is == null ? value : new JsonPrimitive(is);
    }

    /** Whether the stored value is the sent one in the form that its type has: true for 1, a date's milliseconds for its text. */
    static boolean isConverted(JsonElement sent, JsonElement kept) {
        if (sent instanceof JsonArray && kept instanceof JsonPrimitive text && text.isString()) {
            return sent.equals(NewTags.parsed(text.getAsString()));
        }
        if (!(sent instanceof JsonPrimitive mine) || !(kept instanceof JsonPrimitive theirs)) {
            return false;
        }
        if (theirs.isBoolean() || mine.isBoolean()) {
            Boolean is = asBoolean(mine);
            return is != null && is.equals(asBoolean(theirs));
        }
        if (!theirs.isNumber() || !mine.isString()) {
            return false;
        }
        if (isNumber(mine.getAsString())) {
            return !ExactNumbers.isOther(mine, theirs);
        }
        // An XML file writes a date without its milliseconds.
        Long date = asDate(mine.getAsString());
        return date != null && (date == theirs.getAsBigDecimal().longValue()
            || date % 1000 == 0 && date / 1000 == Math.floorDiv(theirs.getAsBigDecimal().longValue(), 1000L));
    }

    private static Boolean asBoolean(JsonPrimitive value) {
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

    private static boolean isDate(JsonPrimitive value) {
        return !value.isBoolean() && (value.isNumber() ? value.getAsBigDecimal().stripTrailingZeros().scale() <= 0
            : asDate(value.getAsString()) != null);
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
            new BigDecimal(text.strip());
            return true;
        } catch (NumberFormatException e) {
            return Set.of("NaN", "Infinity", "-Infinity").contains(text);
        }
    }
}
