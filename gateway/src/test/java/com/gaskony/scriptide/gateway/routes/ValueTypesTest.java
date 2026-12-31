package com.gaskony.scriptide.gateway.routes;

import static org.assertj.core.api.Assertions.assertThat;

import com.google.gson.JsonElement;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

class ValueTypesTest {

    private static JsonElement json(String text) {
        return JsonParser.parseString(text);
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {"Boolean | true", "Boolean | 0", "Boolean | \"FALSE\"", "BooleanArray | [1,\"0\",true,null]", "Float8 | \"1e3\"",
        "Float4 | \"NaN\"", "DateTime | 1767225600000", "Int4 | null", "Int4Array | []", "String | \"yes\"", "Document | [1,2]",
        "DataSet | {\"columns\":[],\"rows\":[]}", "Boolean | {\"bindType\":\"parameter\",\"binding\":\"{p}\"}"})
    void isKept(String type, String value) {
        assertThat(ValueTypes.problem(type, json(value))).isNull();
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {"Boolean | 2 | neither true nor false", "Boolean | \"yes\" | neither true nor false", "Boolean | \"\" | neither true nor false",
        "BooleanArray | [0,5] | neither true nor false", "Float8 | \"true\" | not a number", "Float4 | \"2026-01-01\" | not a number", "DateTime | false | not a date",
        "DateTime | 0.5 | not a date", "DateTime | \"\" | not a date", "Int4 | [1] | not one value", "String | {\"a\":1} | not one value", "Int4Array | 7 | not a list",
        "StringArray | \"a\" | not a list", "DataSet | 300 | not a table", "DataSet | {\"a\":1} | not a table"})
    void isNotKept(String type, String value, String why) {
        assertThat(ValueTypes.problem(type, json(value))).contains(why);
    }

    @Test
    @DisplayName("0 and 1 are false and true for a Boolean, and stay as they are for any other type")
    void asKept() {
        assertThat(ValueTypes.asKept("Boolean", json("1"))).isEqualTo(json("true"));
        assertThat(ValueTypes.asKept("Boolean", json("\"0\""))).isEqualTo(json("false"));
        assertThat(ValueTypes.asKept("BooleanArray", json("[0,1,null]"))).isEqualTo(json("[false,true,null]"));
        assertThat(ValueTypes.asKept("Int4", json("1"))).isEqualTo(json("1"));
        JsonElement same = json("[true]");
        assertThat(ValueTypes.asKept("BooleanArray", same)).isSameAs(same);
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', value = {"1 | true | true", "\"True\" | true | true", "0 | true | false", "\"yes\" | true | false", "true | 1 | true", "\"6 \" | 6 | true",
        "\"6\" | 7 | false", "[1,2] | \"[1, 2]\" | false", "[\"a\",\"b\"] | \"[a]\" | false", "\"abc\" | 5 | false",
        "\"2026-01-01 00:00:00.000\" | 1767225600000 | true", "\"2026-01-01 00:00:00\" | 1767225600003 | false"})
    void isConverted(String sent, String kept, boolean same) {
        assertThat(ValueTypes.isConverted(json(sent), json(kept))).isEqualTo(same);
    }
}
