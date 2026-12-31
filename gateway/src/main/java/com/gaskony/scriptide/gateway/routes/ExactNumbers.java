package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.named;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

import java.math.BigDecimal;
import java.math.BigInteger;

/**
 * Whole numbers beyond 2^53. The platform reads a number as a double when the document names no data type for it, as
 * for a UDT instance's member, and 9007199254740993 then becomes ...992. The same number sent as text keeps every
 * digit, whatever type the member has.
 */
final class ExactNumbers {

    private static final BigInteger DOUBLE = BigInteger.ONE.shiftLeft(53);

    private ExactNumbers() {
    }

    /** The document as it is to be sent: the same object, unless it or a tag in it holds such a number. */
    static JsonObject asText(JsonObject typed) {
        JsonObject tag = named(typed);
        JsonElement value = tag.get("value");
        JsonElement text = value == null ? null
            : tag.get("dataType") instanceof JsonPrimitive type ? ValueTypes.asKept(type.getAsString(), value) : text(value);
        boolean same = text == value;
        JsonArray tags = new JsonArray();
        for (JsonObject child : children(tag)) {
            JsonObject sent = asText(child);
            same &= sent == child;
            tags.add(sent);
        }
        if (same) {
            return typed;
        }
        if (text != null) {
            tag.add("value", text);
        }
        if (!tags.isEmpty()) {
            tag.add("tags", tags);
        }
        return tag;
    }

    /** For a list its own numbers: only a Document has a list in a list, and that keeps every digit and the kind. */
    private static JsonElement text(JsonElement value) {
        if (value instanceof JsonArray array) {
            JsonArray out = new JsonArray();
            boolean same = true;
            for (JsonElement each : array) {
                JsonElement text = each instanceof JsonArray ? each : text(each);
                same &= text == each;
                out.add(text);
            }
            return same ? value : out;
        }
        return value instanceof JsonPrimitive number && number.isNumber() && isBeyondDouble(number)
            ? new JsonPrimitive(number.getAsBigDecimal().toBigInteger().toString()) : value;
    }

    /** Whether it is, or an array holds, a whole number that a double may round and 64 bits hold. */
    static boolean isBeyondDouble(JsonElement value) {
        if (value instanceof JsonArray array) {
            for (JsonElement each : array) {
                if (isBeyondDouble(each)) {
                    return true;
                }
            }
            return false;
        }
        if (!(value instanceof JsonPrimitive primitive) || primitive.isBoolean()
            || TagRouteHandler.misfit(primitive, TagRouteHandler.INT8) != null) {
            return false;
        }
        return new BigDecimal(primitive.getAsString().strip()).toBigInteger().abs().compareTo(DOUBLE) > 0;
    }

    /** Whether text that is a number and a number say the same. */
    static boolean isSameNumber(JsonElement mine, JsonElement theirs) {
        return mine instanceof JsonPrimitive a && theirs instanceof JsonPrimitive b && a.isString() && b.isNumber()
            && TagRouteHandler.misfit(a, TagRouteHandler.INT8) == null && !isOther(a, b);
    }

    /**
     * Whether a number, or text that is one, is there as another number. Exact where a whole number is kept; a Float4's
     * or a Float8's, which is written with a point or an exponent, may lose the digits it has no room for.
     */
    static boolean isOther(JsonElement mine, JsonElement theirs) {
        if (mine instanceof JsonArray sent && theirs instanceof JsonArray held) {
            boolean other = sent.size() != held.size();
            for (int i = 0; i < sent.size() && !other; i++) {
                other = isOther(sent.get(i), held.get(i)) || held.get(i).isJsonNull() && !sent.get(i).isJsonNull();
            }
            return other;
        }
        if (!(mine instanceof JsonPrimitive a) || !(theirs instanceof JsonPrimitive b) || a.isBoolean() || !b.isNumber()) {
            return false;
        }
        try {
            BigDecimal sent = new BigDecimal(a.getAsString().strip());
            String held = b.getAsString();
            if (held.chars().allMatch(c -> c == '-' || Character.isDigit(c))) {
                return sent.compareTo(new BigDecimal(held)) != 0;
            }
            return Math.abs(sent.doubleValue() - b.getAsDouble()) > Math.abs(sent.doubleValue()) * 1e-6;
        } catch (NumberFormatException e) {
            return false;
        }
    }
}
