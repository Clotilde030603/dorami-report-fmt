#!/usr/bin/env swift

import Foundation

#if canImport(AppKit)
import AppKit
#endif

struct Finding: Codable {
    let original: String
    let location: Int
    let length: Int
    let suggestions: [String]
}

struct Result: Codable {
    let version = 1
    let engine = "macos-nsspellchecker"
    let language: String
    let rangeUnit = "utf16"
    let suggestions: [Finding]

    enum CodingKeys: String, CodingKey {
        case version, engine, language, suggestions
        case rangeUnit = "range_unit"
    }
}

struct ErrorResult: Codable {
    let error: String
}

private func writeJSON<T: Encodable>(_ value: T, to handle: FileHandle) {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    guard let data = try? encoder.encode(value) else {
        return
    }
    handle.write(data)
    handle.write(Data("\n".utf8))
}

private func fail(_ message: String, status: Int32 = 2) -> Never {
    writeJSON(ErrorResult(error: message), to: .standardError)
    exit(status)
}

private func parseLanguage(_ arguments: [String]) -> String {
    guard arguments.count == 2, arguments[0] == "--language" else {
        fail("usage: macos_spellcheck.swift --language ko|en")
    }
    let language = arguments[1]
    guard language == "ko" || language == "en" else {
        fail("unsupported language: \(language); expected ko or en")
    }
    return language
}

let language = parseLanguage(Array(CommandLine.arguments.dropFirst()))
let input = FileHandle.standardInput.readDataToEndOfFile()
guard let text = String(data: input, encoding: .utf8) else {
    fail("stdin must be valid UTF-8")
}

#if canImport(AppKit)
let checker = NSSpellChecker.shared
guard checker.availableLanguages.contains(language) else {
    fail("the macOS spelling dictionary for '\(language)' is unavailable")
}

let utf16Length = (text as NSString).length
let documentTag = NSSpellChecker.uniqueSpellDocumentTag()
defer { NSSpellChecker.shared.closeSpellDocument(withTag: documentTag) }

var findings: [Finding] = []
var searchLocation = 0

while searchLocation < utf16Length {
    var wordCount = 0
    let range = checker.checkSpelling(
        of: text,
        startingAt: searchLocation,
        language: language,
        wrap: false,
        inSpellDocumentWithTag: documentTag,
        wordCount: &wordCount
    )
    if range.location == NSNotFound || range.length == 0 {
        break
    }

    let original = (text as NSString).substring(with: range)
    let guesses = checker.guesses(
        forWordRange: range,
        in: text,
        language: language,
        inSpellDocumentWithTag: documentTag
    ) ?? []
    findings.append(Finding(
        original: original,
        location: range.location,
        length: range.length,
        suggestions: guesses
    ))
    searchLocation = NSMaxRange(range)
}

writeJSON(Result(language: language, suggestions: findings), to: .standardOutput)
#else
fail("macOS NSSpellChecker is unavailable on this platform")
#endif
