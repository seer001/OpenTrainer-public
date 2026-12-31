#!/usr/bin/swift

import Darwin
import Foundation
import ServiceManagement

func fail(_ message: String) {
    FileHandle.standardError.write(Data(("error: \(message)\n").utf8))
}

var allowMissing = false
var paths: [String] = []
for argument in CommandLine.arguments.dropFirst() {
    if argument == "--allow-missing" {
        allowMissing = true
    } else if argument.hasPrefix("-") {
        fail("unknown argument: \(argument)")
        exit(2)
    } else {
        paths.append(argument)
    }
}

guard !paths.isEmpty else {
    fail("at least one legacy LaunchAgent plist is required")
    exit(2)
}

var blocked = false
for path in paths {
    let url = URL(fileURLWithPath: path).standardizedFileURL
    let name = url.lastPathComponent
    guard url.path.hasPrefix("/"), url.pathExtension == "plist" else {
        fail("invalid legacy LaunchAgent plist path: \(name)")
        blocked = true
        continue
    }

    switch SMAppService.statusForLegacyPlist(at: url) {
    case .enabled:
        continue
    case .notRegistered where allowMissing:
        continue
    case .requiresApproval:
        fail(
            "macOS background execution requires approval for \(name); "
                + "enable every opentrainer item in System Settings > General > "
                + "Login Items & Extensions > Allow in Background, then rerun "
                + "scripts/install.sh --repair-jobs"
        )
        blocked = true
    case .notRegistered:
        fail("macOS background item is not registered: \(name)")
        blocked = true
    case .notFound:
        fail("macOS background item was not found: \(name)")
        blocked = true
    @unknown default:
        fail("macOS returned an unknown background-item status for \(name)")
        blocked = true
    }
}

exit(blocked ? 1 : 0)
