#include "motionbeat/coordinate_config_loader.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <map>
#include <sstream>
#include <string>

namespace motionbeat {

namespace {

class Sha256 {
public:
    Sha256() { reset(); }

    void reset() {
        state_[0] = 0x6a09e667u; state_[1] = 0xbb67ae85u;
        state_[2] = 0x3c6ef372u; state_[3] = 0xa54ff53au;
        state_[4] = 0x510e527fu; state_[5] = 0x9b05688cu;
        state_[6] = 0x1f83d9abu; state_[7] = 0x5be0cd19u;
        bit_count_ = 0;
        buffer_len_ = 0;
    }

    void update(const std::uint8_t* data, std::size_t len) {
        bit_count_ += static_cast<std::uint64_t>(len) * 8;
        while (len > 0) {
            std::size_t take = std::min(len, 64u - buffer_len_);
            std::memcpy(buffer_ + buffer_len_, data, take);
            buffer_len_ += take;
            data += take;
            len -= take;
            if (buffer_len_ == 64) {
                process_block(buffer_);
                buffer_len_ = 0;
            }
        }
    }

    std::string finalize() {
        buffer_[buffer_len_++] = 0x80;
        if (buffer_len_ > 56) {
            while (buffer_len_ < 64) buffer_[buffer_len_++] = 0;
            process_block(buffer_);
            buffer_len_ = 0;
        }
        while (buffer_len_ < 56) buffer_[buffer_len_++] = 0;
        for (int i = 7; i >= 0; --i) {
            buffer_[buffer_len_++] =
                static_cast<std::uint8_t>((bit_count_ >> (i * 8)) & 0xFF);
        }
        process_block(buffer_);

        std::ostringstream oss;
        for (int i = 0; i < 8; ++i) {
            char buf[9];
            std::snprintf(buf, sizeof(buf), "%08x", state_[i]);
            oss << buf;
        }
        return oss.str();
    }

private:
    static std::uint32_t rotr(std::uint32_t x, int n) {
        return (x >> n) | (x << (32 - n));
    }

    void process_block(const std::uint8_t* block) {
        static const std::uint32_t K[64] = {
            0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,
            0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
            0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,
            0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
            0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,
            0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
            0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,
            0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
            0x27b70a4au,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,
            0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
            0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,
            0xd192e819u,0xd6990623u,0xf40e3585u,0x106aa070u,
            0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,
            0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
            0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,
            0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u,
        };

        std::uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            w[i] = (static_cast<std::uint32_t>(block[i*4]) << 24) |
                   (static_cast<std::uint32_t>(block[i*4+1]) << 16) |
                   (static_cast<std::uint32_t>(block[i*4+2]) << 8) |
                   static_cast<std::uint32_t>(block[i*4+3]);
        }
        for (int i = 16; i < 64; ++i) {
            std::uint32_t s0 = rotr(w[i-15], 7) ^ rotr(w[i-15], 18) ^ (w[i-15] >> 3);
            std::uint32_t s1 = rotr(w[i-2], 17) ^ rotr(w[i-2], 19) ^ (w[i-2] >> 10);
            w[i] = w[i-16] + s0 + w[i-7] + s1;
        }

        std::uint32_t a = state_[0], b = state_[1], c = state_[2], d = state_[3];
        std::uint32_t e = state_[4], f = state_[5], g = state_[6], h = state_[7];

        for (int i = 0; i < 64; ++i) {
            std::uint32_t S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
            std::uint32_t ch = (e & f) ^ (~e & g);
            std::uint32_t temp1 = h + S1 + ch + K[i] + w[i];
            std::uint32_t S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
            std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            std::uint32_t temp2 = S0 + maj;
            h = g; g = f; f = e; e = d + temp1;
            d = c; c = b; b = a; a = temp1 + temp2;
        }

        state_[0] += a; state_[1] += b; state_[2] += c; state_[3] += d;
        state_[4] += e; state_[5] += f; state_[6] += g; state_[7] += h;
    }

    std::uint32_t state_[8]{};
    std::uint8_t buffer_[64]{};
    std::size_t buffer_len_ = 0;
    std::uint64_t bit_count_ = 0;
};

class JsonParser {
public:
    JsonParser(const std::string& text) : text_(text), pos_(0) {}

    bool parse_object() {
        skip_ws();
        if (!expect_char('{')) return false;
        skip_ws();
        if (peek() == '}') { advance(); return true; }
        while (true) {
            skip_ws();
            std::string key;
            if (!parse_string(key)) return false;
            skip_ws();
            if (!expect_char(':')) return false;
            skip_ws();
            std::string value;
            int val_type = parse_value(value);
            if (val_type < 0) return false;
            fields_[key] = {value, val_type};
            skip_ws();
            char c = peek();
            if (c == ',') { advance(); continue; }
            if (c == '}') { advance(); return true; }
            return false;
        }
    }

    bool get_int(const std::string& key, long& out) const {
        auto it = fields_.find(key);
        if (it == fields_.end()) return false;
        if (it->second.type != 2) return false;
        try { out = std::stol(it->second.value); return true; }
        catch (...) { return false; }
    }

    bool get_float(const std::string& key, double& out) const {
        auto it = fields_.find(key);
        if (it == fields_.end()) return false;
        if (it->second.type != 2) return false;
        try { out = std::stod(it->second.value); return true; }
        catch (...) { return false; }
    }

    bool get_string(const std::string& key, std::string& out) const {
        auto it = fields_.find(key);
        if (it == fields_.end()) return false;
        if (it->second.type != 1) return false;
        out = it->second.value;
        return true;
    }

    bool has(const std::string& key) const {
        return fields_.find(key) != fields_.end();
    }

    std::string error() const { return error_; }

private:
    struct Field {
        std::string value;
        int type;  // 1=string, 2=number, 3=bool/null
    };

    void skip_ws() {
        while (pos_ < text_.size() &&
               std::isspace(static_cast<unsigned char>(text_[pos_]))) {
            ++pos_;
        }
    }

    char peek() const {
        return pos_ < text_.size() ? text_[pos_] : '\0';
    }

    void advance() { ++pos_; }

    bool expect_char(char c) {
        if (peek() != c) {
            error_ = "expected '" + std::string(1, c) + "' at pos " +
                     std::to_string(pos_);
            return false;
        }
        advance();
        return true;
    }

    bool parse_string(std::string& out) {
        if (!expect_char('"')) return false;
        out.clear();
        while (pos_ < text_.size() && text_[pos_] != '"') {
            if (text_[pos_] == '\\' && pos_ + 1 < text_.size()) {
                ++pos_;
                switch (text_[pos_]) {
                    case 'n': out += '\n'; break;
                    case 't': out += '\t'; break;
                    case '"': out += '"'; break;
                    case '\\': out += '\\'; break;
                    case '/': out += '/'; break;
                    default: out += text_[pos_]; break;
                }
            } else {
                out += text_[pos_];
            }
            ++pos_;
        }
        if (!expect_char('"')) return false;
        return true;
    }

    int parse_value(std::string& out) {
        char c = peek();
        if (c == '"') {
            if (!parse_string(out)) return -1;
            return 1;
        }
        if (c == 't' || c == 'f' || c == 'n') {
            out.clear();
            while (pos_ < text_.size() &&
                   std::isalpha(static_cast<unsigned char>(text_[pos_]))) {
                out += text_[pos_];
                ++pos_;
            }
            return 3;
        }
        if (c == '-' || c == '+' || std::isdigit(static_cast<unsigned char>(c))) {
            out.clear();
            if (c == '-' || c == '+') { out += c; advance(); }
            while (pos_ < text_.size()) {
                char ch = text_[pos_];
                if (std::isdigit(static_cast<unsigned char>(ch)) ||
                    ch == '.' || ch == 'e' || ch == 'E' || ch == '+' || ch == '-') {
                    out += ch;
                    ++pos_;
                } else {
                    break;
                }
            }
            return 2;
        }
        error_ = "unexpected char '" + std::string(1, c) + "' at pos " +
                 std::to_string(pos_);
        return -1;
    }

    const std::string& text_;
    std::size_t pos_;
    std::string error_;
    std::map<std::string, Field> fields_;
};

}  // namespace

std::string sha256_file(const std::string& path) noexcept {
    std::ifstream f(path, std::ios::binary);
    if (!f) return "";
    Sha256 hash;
    std::uint8_t buf[8192];
    while (f) {
        f.read(reinterpret_cast<char*>(buf), sizeof(buf));
        auto n = static_cast<std::size_t>(f.gcount());
        if (n > 0) hash.update(buf, n);
    }
    return hash.finalize();
}

std::string sha256_string(const std::string& data) noexcept {
    Sha256 hash;
    hash.update(reinterpret_cast<const std::uint8_t*>(data.data()),
                data.size());
    return hash.finalize();
}

bool validate_coordinate_config(
    const CoordinateConfig& config,
    std::string& error_message
) noexcept {
    if (config.horizontal_axis > 2u) {
        error_message = "horizontal_axis=" +
            std::to_string(config.horizontal_axis) + " not in {0,1,2}";
        return false;
    }
    if (config.vertical_axis > 2u) {
        error_message = "vertical_axis=" +
            std::to_string(config.vertical_axis) + " not in {0,1,2}";
        return false;
    }
    if (config.horizontal_axis == config.vertical_axis) {
        error_message = "horizontal_axis == vertical_axis (" +
            std::to_string(config.horizontal_axis) + ")";
        return false;
    }
    if (!std::isfinite(config.horizontal_sign) ||
        (config.horizontal_sign != 1.0f && config.horizontal_sign != -1.0f)) {
        error_message = "horizontal_sign must be +1.0 or -1.0";
        return false;
    }
    if (!std::isfinite(config.vertical_sign) ||
        (config.vertical_sign != 1.0f && config.vertical_sign != -1.0f)) {
        error_message = "vertical_sign must be +1.0 or -1.0";
        return false;
    }
    error_message.clear();
    return true;
}

CoordinateConfigLoadResult load_coordinate_config_json(
    const std::string& path
) noexcept {
    CoordinateConfigLoadResult result;
    result.config_path = path;

    std::ifstream f(path);
    if (!f) {
        result.error_message = "cannot open file: " + path;
        return result;
    }
    std::stringstream ss;
    ss << f.rdbuf();
    std::string content = ss.str();

    result.config_sha256 = sha256_file(path);

    JsonParser parser(content);
    if (!parser.parse_object()) {
        result.error_message = "JSON parse error: " + parser.error();
        return result;
    }

    long h_axis = 0, v_axis = 1;
    double h_sign = 1.0, v_sign = 1.0;

    if (parser.has("horizontal_axis")) {
        if (!parser.get_int("horizontal_axis", h_axis)) {
            result.error_message = "horizontal_axis is not a valid integer";
            return result;
        }
    }
    if (parser.has("vertical_axis")) {
        if (!parser.get_int("vertical_axis", v_axis)) {
            result.error_message = "vertical_axis is not a valid integer";
            return result;
        }
    }
    if (parser.has("horizontal_sign")) {
        if (!parser.get_float("horizontal_sign", h_sign)) {
            result.error_message = "horizontal_sign is not a valid number";
            return result;
        }
    }
    if (parser.has("vertical_sign")) {
        if (!parser.get_float("vertical_sign", v_sign)) {
            result.error_message = "vertical_sign is not a valid number";
            return result;
        }
    }

    parser.get_string("wearing_pose", result.wearing_pose);
    parser.get_string("calibration_session_id", result.calibration_session_id);
    parser.get_string("calibration_source", result.calibration_source);

    result.config.horizontal_axis = static_cast<std::uint32_t>(h_axis);
    result.config.vertical_axis = static_cast<std::uint32_t>(v_axis);
    result.config.horizontal_sign = static_cast<float>(h_sign);
    result.config.vertical_sign = static_cast<float>(v_sign);

    if (!validate_coordinate_config(result.config, result.error_message)) {
        return result;
    }

    result.ok = true;
    return result;
}

}  // namespace motionbeat
