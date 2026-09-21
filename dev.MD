-Remove timestamped lrc generation -> Use normal lrc for Ollama content gen

âœ… Ollama fully stopped
Traceback (most recent call last):
  File "D:\CODE\Python\Projects\YTAuto\main.py", line 4, in <module>
    init_pipeline()
    ~~~~~~~~~~~~~^^
  File "D:\CODE\Python\Projects\YTAuto\pipeline.py", line 157, in init_pipeline
    bg_result = generate_bg_image_and_details(run_id, lyrics, request)
  File "D:\CODE\Python\Projects\YTAuto\bg_process\bg.py", line 245, in generate_bg_image_and_details
    scene = generate_bg_prompt(lrc_text, request_prompt)
  File "D:\CODE\Python\Projects\YTAuto\bg_process\bg.py", line 153, in generate_bg_prompt
    response = ollama.chat(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        keep_alive=0,
    )
  File "D:\CODE\Python\Projects\YTAuto\venv\Lib\site-packages\ollama\_client.py", line 365, in chat
    return self._request(
           ~~~~~~~~~~~~~^
      ChatResponse,
      ^^^^^^^^^^^^^
    ...<14 lines>...
      stream=stream,
      ^^^^^^^^^^^^^^
    )
    ^
  File "D:\CODE\Python\Projects\YTAuto\venv\Lib\site-packages\ollama\_client.py", line 189, in _request
    return cls(**self._request_raw(*args, **kwargs).json())
                 ~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^
  File "D:\CODE\Python\Projects\YTAuto\venv\Lib\site-packages\ollama\_client.py", line 133, in _request_raw
    raise ResponseError(e.response.text, e.response.status_code) from None
ollama._types.ResponseError: llama runner process has terminated: error loading model: unable to allocate CPU buffer
panic: (status code: 500)