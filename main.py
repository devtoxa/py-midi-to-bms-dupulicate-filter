import os
from pydub import AudioSegment
import pretty_midi

WAV_DIR = "source/wav"
MIDI_DIR = "source/midi"
OUTPUT_DIR = os.path.join("output", "combined")

def int_to_36(n):
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if n > 1295: return "ZZ"
    return chars[(n // 36) % 36] + chars[n % 36]

def process_combined_bms():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    midi_files = [f for f in os.listdir(MIDI_DIR) if f.lower().endswith(('.mid', '.midi'))]
    if not midi_files:
        print("MIDI 파일이 없습니다.")
        return

    all_notes = []
    wav_definitions = []
    global_note_counter = 1
    
    # --- MIDI 속성 기반 중복 관리 ---
    # { (pitch, duration_ms, velocity): wav_id }
    midi_note_cache = {} 

    try:
        first_midi_path = os.path.join(MIDI_DIR, midi_files[0])
        first_midi = pretty_midi.PrettyMIDI(first_midi_path)
        bpm = first_midi.get_tempo_changes()[1][0]
    except Exception:
        bpm = 120.0

    print(f"작업 시작... (기준 BPM: {bpm:.2f})")

    for m_file in midi_files:
        base_name = os.path.splitext(m_file)[0]
        wav_path = os.path.join(WAV_DIR, base_name + ".wav")
        midi_path = os.path.join(MIDI_DIR, m_file)

        if not os.path.exists(wav_path):
            print(f"경고: {wav_path}를 찾을 수 없어 건너뜁니다.")
            continue

        audio = AudioSegment.from_wav(wav_path)
        midi_data = pretty_midi.PrettyMIDI(midi_path)

        for instrument in midi_data.instruments:
            # 시간 순 정렬
            notes = sorted(instrument.notes, key=lambda x: x.start)
            
            for note in notes:
                # 1. MIDI 노트의 특징 추출 (음정, 길이, 강도)
                # 길이는 소수점 오차 방지를 위해 ms 단위 정수로 변환
                duration_ms = int(round((note.end - note.start) * 1000))
                note_key = (note.pitch, duration_ms, note.velocity)

                # 2. 캐시 확인 및 처리
                if note_key in midi_note_cache:
                    # 이미 추출된 적 있는 동일한 미디 속성이면 ID 재사용
                    wav_id = midi_note_cache[note_key]
                else:
                    # 새로운 속성의 노트인 경우 오디오 추출
                    if global_note_counter > 1295:
                        print("최대 ID 개수 초과!")
                        break

                    start_ms = int(note.start * 1000)
                    end_ms = start_ms + duration_ms
                    
                    # 최소 길이 보장 및 페이드 아웃
                    if duration_ms < 50: end_ms = start_ms + 50
                    extract = audio[start_ms:end_ms]
                    if len(extract) > 50:
                        extract = extract.fade_out(50)

                    # 파일 저장
                    wav_id = int_to_36(global_note_counter)
                    wave_filename = f"key_{global_note_counter:04d}.wav"
                    save_path = os.path.join(OUTPUT_DIR, wave_filename)
                    extract.export(save_path, format="wav")

                    # 정의문 추가 및 캐시 등록
                    wav_definitions.append(f"#WAV{wav_id} {wave_filename}")
                    midi_note_cache[note_key] = wav_id
                    global_note_counter += 1

                # 3. 타임라인 리스트에 추가 (시작 시간, 할당된 ID)
                all_notes.append((note.start, wav_id))

    # --- 이후 BMS 생성 로직 (동일) ---
    all_notes.sort()
    measure_data = {}
    seconds_per_measure = (60.0 / bpm) * 4
    RESOLUTION = 192 

    for start_time, wav_id in all_notes:
        measure_num = int(start_time / seconds_per_measure)
        rel_pos_raw = (start_time % seconds_per_measure) / seconds_per_measure
        rel_pos = int(round(rel_pos_raw * (RESOLUTION - 1)))

        if measure_num not in measure_data:
            measure_data[measure_num] = {}
        if rel_pos not in measure_data[measure_num]:
            measure_data[measure_num][rel_pos] = []
        measure_data[measure_num][rel_pos].append(wav_id)

    bms_content = [
        f"#TITLE Combined_Project", f"#ARTIST Multi_MIDI_Export",
        f"#PLAYER 1", f"#BPM {bpm:.2f}", f"#LNTYPE 1", ""
    ]
    bms_content.extend(wav_definitions)
    bms_content.append("")

    for m in sorted(measure_data.keys()):
        max_layers = max(len(ids) for ids in measure_data[m].values())
        for layer in range(max_layers):
            data_seq = ["00"] * RESOLUTION
            for pos, wav_ids in measure_data[m].items():
                if layer < len(wav_ids):
                    data_seq[pos] = wav_ids[layer]
            bms_content.append(f"#{m:03d}01:{''.join(data_seq)}")

    bms_file_path = os.path.join(OUTPUT_DIR, "combined.bms")
    with open(bms_file_path, "w", encoding="cp949", errors="replace") as f:
        f.write("\n".join(bms_content))

    print(f"\n성공적으로 완료되었습니다!")
    print(f"고유 MIDI 노트(추출된 파일): {len(midi_note_cache)}개")
    print(f"재사용된 노트 횟수: {len(all_notes) - len(midi_note_cache)}번")

if __name__ == "__main__":
    process_combined_bms()