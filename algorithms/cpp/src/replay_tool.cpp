#include "motionbeat/annotation.hpp"
#include "motionbeat/csv_loader.hpp"
#include "motionbeat/evaluator.hpp"
#include "motionbeat/replay_session.hpp"

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

namespace {

using namespace motionbeat;

struct CliArgs {
    std::string input_path;
    std::string annotations_path;
    std::string output_dir = "./output";
    std::string data_source = "synthetic";
    std::uint64_t tolerance_ms = 500;
    bool help = false;
    bool error = false;
};

void print_usage() {
    std::cerr <<
        "Usage: replay_tool --input <imu.csv> [options]\n\n"
        "Options:\n"
        "  --input <path>        IMU CSV file (required)\n"
        "  --annotations <path>  Annotation CSV file (optional)\n"
        "  --output <dir>        Output directory (default: ./output)\n"
        "  --tolerance <ms>      Matching tolerance in ms (default: 500)\n"
        "  --data-source <name>  Data source label (default: synthetic)\n"
        "  --help                Show this message\n";
}

CliArgs parse_args(int argc, char** argv) {
    CliArgs args{};
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--help" || arg == "-h") {
            args.help = true;
        } else if (arg == "--input" && i + 1 < argc) {
            args.input_path = argv[++i];
        } else if (arg == "--annotations" && i + 1 < argc) {
            args.annotations_path = argv[++i];
        } else if (arg == "--output" && i + 1 < argc) {
            args.output_dir = argv[++i];
        } else if (arg == "--tolerance" && i + 1 < argc) {
            try {
                args.tolerance_ms = std::stoull(argv[++i]);
            } catch (...) {
                args.error = true;
            }
        } else if (arg == "--data-source" && i + 1 < argc) {
            args.data_source = argv[++i];
        } else {
            args.error = true;
        }
    }
    if (args.input_path.empty() && !args.help) {
        args.error = true;
    }
    return args;
}

ReplaySessionConfig make_default_config() {
    ReplaySessionConfig c{};
    return c;
}

void write_segments_csv(
    const std::string& path,
    const std::vector<ReplayEvent>& events
) {
    std::ofstream f(path);
    f << "start_ms,end_ms,peak_ms,sample_count,peak_gyro_dps,"
      << "peak_dyn_accel_g,termination\n";
    for (const auto& ev : events) {
        const auto& s = ev.segment;
        const char* term = "Normal";
        if (s.termination == SegmentTermination::MaxDurationExceeded)
            term = "MaxDurationExceeded";
        else if (s.termination == SegmentTermination::DataInterrupted)
            term = "DataInterrupted";
        f << s.start_timestamp_ms << ','
          << s.end_timestamp_ms << ','
          << s.peak_timestamp_ms << ','
          << s.sample_count << ','
          << s.peak_gyro_norm_dps << ','
          << s.peak_dynamic_accel_g << ','
          << term << '\n';
    }
}

void write_events_csv(
    const std::string& path,
    const std::vector<ReplayEvent>& events
) {
    std::ofstream f(path);
    f << "segment_id,event_id,label,start_ms,end_ms,peak_ms,confidence,"
      << "classify_status,rejection_reason,flushed\n";
    for (const auto& ev : events) {
        const char* status = "Accepted";
        switch (ev.classify_status) {
            case ClassifyStatus::Accepted: status = "Accepted"; break;
            case ClassifyStatus::RejectedUnknown: status = "RejectedUnknown"; break;
            case ClassifyStatus::RejectedAbnormal: status = "RejectedAbnormal"; break;
            case ClassifyStatus::RejectedDuplicate: status = "RejectedDuplicate"; break;
            case ClassifyStatus::RejectedInvalidFeature: status = "RejectedInvalidFeature"; break;
            case ClassifyStatus::InvalidConfiguration: status = "InvalidConfiguration"; break;
        }
        f << ev.segment_id << ','
          << ev.gesture.event_id << ','
          << label_to_string(ev.gesture.label) << ','
          << ev.gesture.start_timestamp_ms << ','
          << ev.gesture.end_timestamp_ms << ','
          << ev.gesture.timestamp_ms << ','
          << ev.gesture.confidence << ','
          << status << ','
          << ev.rejection_reason << ','
          << (ev.flushed ? "true" : "false") << '\n';
    }
}

}  // namespace

int main(int argc, char** argv) {
    const CliArgs args = parse_args(argc, argv);

    if (args.help) {
        print_usage();
        return 0;
    }
    if (args.error) {
        print_usage();
        return 1;
    }

    std::cerr << "Loading IMU CSV: " << args.input_path << '\n';
    const CsvLoadResult csv = load_imu_csv(args.input_path);
    if (csv.status != CsvLoadStatus::Ok && csv.samples.empty()) {
        std::cerr << "Error: " << csv.error_message << '\n';
        return 1;
    }
    std::cerr << "  Loaded " << csv.valid_samples << " samples";
    if (!csv.warnings.empty())
        std::cerr << " (" << csv.warnings.size() << " warnings)";
    if (!csv.errors.empty())
        std::cerr << " (" << csv.errors.size() << " errors)";
    std::cerr << '\n';
    for (const auto& w : csv.warnings) {
        std::cerr << "  WARN line " << w.line_number << ": " << w.message << '\n';
    }
    for (const auto& e : csv.errors) {
        std::cerr << "  ERR  line " << e.line_number << ": " << e.message << '\n';
    }

    std::vector<ReplayEvent> all_events;
    GestureReplaySession session(make_default_config());

    for (const auto& s : csv.samples) {
        ReplayEvent ev{};
        session.process_sample(s, ev);
        if (ev.segment.sample_count > 0 ||
            ev.classify_status != ClassifyStatus::Accepted) {
            all_events.push_back(ev);
        }
    }

    std::vector<ReplayEvent> pending;
    session.finish(pending);
    for (const auto& ev : pending) {
        all_events.push_back(ev);
    }

    std::cerr << "  Detected " << all_events.size() << " segment(s)\n";

    std::filesystem::create_directories(args.output_dir);
    write_segments_csv(args.output_dir + "/segments.csv", all_events);
    write_events_csv(args.output_dir + "/events.csv", all_events);

    std::uint64_t duration_ms = 0;
    if (!csv.samples.empty()) {
        duration_ms = csv.samples.back().timestamp_ms -
                      csv.samples.front().timestamp_ms;
    }

    if (!args.annotations_path.empty()) {
        std::cerr << "Loading annotations: " << args.annotations_path << '\n';
        const AnnotationLoadResult ann = load_annotations(args.annotations_path);
        if (ann.status != AnnotationLoadStatus::Ok && ann.annotations.empty()) {
            std::cerr << "Error: " << ann.error_message << '\n';
            return 1;
        }
        std::cerr << "  Loaded " << ann.annotations.size() << " annotations\n";
        for (const auto& e : ann.errors) {
            std::cerr << "  ERR  line " << e.line_number
                      << ": " << e.message << '\n';
        }

        std::vector<PredictedGesture> preds;
        for (const auto& ev : all_events) {
            if (ev.classify_status == ClassifyStatus::Accepted &&
                ev.gesture.label != GestureLabel::Unknown) {
                PredictedGesture p{};
                p.label = ev.gesture.label;
                p.start_timestamp_ms = ev.gesture.start_timestamp_ms;
                p.end_timestamp_ms = ev.gesture.end_timestamp_ms;
                p.timestamp_ms = ev.gesture.timestamp_ms;
                preds.push_back(p);
            }
        }

        MatchConfig mc{};
        mc.tolerance_ms = args.tolerance_ms;
        const EvaluationReport report = evaluate(
            ann.annotations, preds, mc, duration_ms);

        std::ofstream json_f(args.output_dir + "/metrics.json");
        json_f << format_json(report);

        std::uint32_t flushed_count = 0;
        for (const auto& ev : all_events) {
            if (ev.flushed) ++flushed_count;
        }

        std::ofstream txt_f(args.output_dir + "/report.txt");
        txt_f << "Data source: " << args.data_source << '\n';
        txt_f << "Flushed events: " << flushed_count << '\n';
        txt_f << format_report(report);

        std::cerr << "\nData source: " << args.data_source << '\n';
        std::cerr << "Flushed events: " << flushed_count << '\n';
        std::cerr << '\n' << format_report(report);
    } else {
        std::ofstream txt_f(args.output_dir + "/report.txt");
        txt_f << "=== MotionBeat Replay Report ===\n\n";
        txt_f << "Data source: " << args.data_source << '\n';
        txt_f << "Input: " << args.input_path << '\n';
        txt_f << "Samples: " << csv.valid_samples << '\n';
        txt_f << "Segments: " << all_events.size() << '\n';
        txt_f << "\nNo annotations provided; skipping evaluation.\n";
        if (args.data_source == "synthetic") {
            txt_f << "\nNOTE: Synthetic data; real device evaluation not performed.\n";
        } else {
            txt_f << "\nNOTE: Real device data; evaluation results are preliminary.\n";
        }
    }

    std::cerr << "Output written to: " << args.output_dir << '\n';
    return 0;
}
